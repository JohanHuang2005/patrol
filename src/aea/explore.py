"""Explore direction tracking, sanity bounds, and outcome bookkeeping."""

from __future__ import annotations

import re
from typing import Any

from aea.campaign import CampaignSpec
from aea.state import CampaignState, RunRecord

# Generic safe ranges — project-specific can extend later via contract.
DEFAULT_SANITY: dict[str, tuple[float, float]] = {
    "lr": (1e-8, 1.0),
    "learning_rate": (1e-8, 1.0),
    "batch_size": (1, 4096),
    "epochs": (1, 10000),
    "dropout": (0.0, 0.99),
    "weight_decay": (0.0, 1.0),
    "grad_clip": (0.0, 100.0),
    "warmup_epochs": (0, 1000),
    "n_layers": (1, 64),
    "n_heads": (1, 64),
    "d_model": (8, 4096),
    "width": (1, 8192),
    "hidden": (1, 8192),
    "patch_len": (1, 512),
    "stride": (1, 512),
    "seq_len": (1, 100000),
    "pred_len": (1, 100000),
}

DIRECTION_FAIL_LIMIT = 3


def direction_key(overrides: list[str]) -> str:
    """Stable direction id from override key set (order-independent)."""
    keys: list[str] = []
    for line in overrides or []:
        if "=" not in line:
            continue
        keys.append(line.split("=", 1)[0].strip())
    return ",".join(sorted(dict.fromkeys(keys)))


def parse_override_map(overrides: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in overrides or []:
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def check_sanity(overrides: list[str], *, bounds: dict[str, tuple[float, float]] | None = None) -> str | None:
    """Return reject reason if any numeric override is absurd; else None."""
    bounds = bounds or DEFAULT_SANITY
    for k, v in parse_override_map(overrides).items():
        if k not in bounds:
            continue
        lo, hi = bounds[k]
        try:
            num = float(v)
        except ValueError:
            continue
        if num < lo or num > hi:
            return f"sanity_bounds:{k}={v} not in [{lo}, {hi}]"
    return None


def global_best(state: CampaignState, spec: CampaignSpec) -> tuple[str | None, float | None]:
    best_id: str | None = None
    best_val: float | None = None
    higher = spec.objective.higher_is_better
    for r in state.runs.values():
        if not r.metric or r.metric.best is None:
            continue
        val = float(r.metric.best)
        if best_val is None:
            best_val, best_id = val, r.run_id
        elif higher and val > best_val:
            best_val, best_id = val, r.run_id
        elif not higher and val < best_val:
            best_val, best_id = val, r.run_id
    return best_id, best_val


def baseline_run(state: CampaignState) -> RunRecord | None:
    """First seed-like run (no explored_from), else earliest created."""
    seeds = [r for r in state.runs.values() if not r.explored_from]
    if seeds:
        return min(seeds, key=lambda r: r.created_at)
    if state.runs:
        return min(state.runs.values(), key=lambda r: r.created_at)
    return None


def reference_metric(state: CampaignState, spec: CampaignSpec) -> float | None:
    """Prefer global best; fall back to baseline best/final."""
    _bid, best = global_best(state, spec)
    if best is not None:
        return best
    base = baseline_run(state)
    if base and base.metric:
        if base.metric.best is not None:
            return float(base.metric.best)
        if base.metric.final is not None:
            return float(base.metric.final)
    return None


def direction_exhausted(state: CampaignState, direction: str, *, limit: int = DIRECTION_FAIL_LIMIT) -> bool:
    if not direction:
        return False
    stats = (state.explore_dirs or {}).get(direction) or {}
    return int(stats.get("consecutive_failures") or 0) >= limit


def exhausted_directions(state: CampaignState, *, limit: int = DIRECTION_FAIL_LIMIT) -> list[str]:
    out: list[str] = []
    for d, stats in (state.explore_dirs or {}).items():
        if int((stats or {}).get("consecutive_failures") or 0) >= limit:
            out.append(d)
    return sorted(out)


def metric_worse(*, value: float, reference: float, higher_is_better: bool) -> bool:
    if higher_is_better:
        return value < reference
    return value > reference


def record_explore_outcome(state: CampaignState, spec: CampaignSpec, rec: RunRecord) -> dict[str, Any] | None:
    """Update direction consecutive-failure counters after a child run finishes.

    Returns a small audit dict if an outcome was recorded, else None.
    """
    if not rec.explored_from:
        return None
    if rec.status not in ("done", "failed", "stalled"):
        return None
    if rec.explore_outcome_recorded:
        return None

    direction = rec.explore_direction or direction_key((rec.launch or {}).get("overrides") or [])
    if not direction:
        rec.explore_outcome_recorded = True
        return None

    stats = state.explore_dirs.setdefault(direction, {"consecutive_failures": 0, "trials": 0})
    stats["trials"] = int(stats.get("trials") or 0) + 1
    ref = rec.reference_metric
    if ref is None:
        ref = reference_metric(state, spec)

    worse = False
    child_best: float | None = None
    if rec.status in ("failed", "stalled"):
        worse = True
    elif rec.metric and rec.metric.best is not None and ref is not None:
        child_best = float(rec.metric.best)
        worse = metric_worse(value=child_best, reference=float(ref), higher_is_better=spec.objective.higher_is_better)
    elif rec.metric and rec.metric.best is None:
        worse = True

    if worse:
        stats["consecutive_failures"] = int(stats.get("consecutive_failures") or 0) + 1
    else:
        stats["consecutive_failures"] = 0

    stats["last_run_id"] = rec.run_id
    stats["last_worse"] = worse
    if child_best is not None:
        stats["last_best"] = child_best
    if ref is not None:
        stats["last_reference"] = float(ref)

    rec.explore_outcome_recorded = True
    return {
        "direction": direction,
        "worse": worse,
        "consecutive_failures": stats["consecutive_failures"],
        "child_best": child_best,
        "reference": ref,
        "exhausted": int(stats["consecutive_failures"]) >= DIRECTION_FAIL_LIMIT,
    }


def override_delta_keys(parent: RunRecord | None, child_overrides: list[str]) -> list[str]:
    """Keys that differ from parent launch overrides (explore knobs)."""
    parent_map = parse_override_map((parent.launch or {}).get("overrides") or []) if parent else {}
    child_map = parse_override_map(child_overrides)
    keys = []
    for k, v in child_map.items():
        if parent_map.get(k) != v:
            keys.append(k)
    return sorted(keys)
