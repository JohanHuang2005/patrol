"""Experiment-skill owned policy defaults.

Hardware, sanity, explore/patrol timing, and campaign budgets live here so
device/task adapters can fork this skill without editing the agent runtime.
Env vars (PATROL_GPU_*, PATROL_MAX_QUEUE_DEPTH) remain optional ops overrides at
runtime when present.
"""

from __future__ import annotations

import re
from typing import Any

# --- Hardware / cluster -------------------------------------------------

DEFAULT_HARDWARE: dict[str, Any] = {
    "idle_mem_mb": 8000,
    "idle_util_pct": 50,
    "idle_min_free_mb": 4000,
    # Per-launch reservation until nvidia-smi reflects new process memory.
    "launch_reserve_mb": 2048,
    # Conservative first wave: one job per GPU; patrol may raise after observing mem.
    "max_jobs_per_gpu": 1,
    # None => max(2, 2 × usable GPU count) at enqueue time
    "max_queue_depth": None,
    "allow_other_user": False,
}

# --- Sanity bounds (numeric override guardrails) ------------------------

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

# --- Explore / patrol timing --------------------------------------------

DEFAULT_EXPLORE: dict[str, Any] = {
    "max_new_variants_per_tick": 2,
    "quiet_sec": 180,
    "stall_sec": 1800,
}

DEFAULT_PATROL: dict[str, Any] = {
    "interval_sec": 300,
    "timeout_sec": 600,
}

# --- Campaign budgets ---------------------------------------------------

DEFAULT_CAMPAIGN_BUDGETS: dict[str, float | int] = {
    "max_runs": 96,
    "max_llm_calls": 512,
    "max_wall_hours": 96.0,
}


def sanity_bounds_for_yaml() -> dict[str, list[float]]:
    """YAML-friendly list pairs for campaign materialization."""
    return {k: [float(lo), float(hi)] for k, (lo, hi) in DEFAULT_SANITY.items()}


def parse_sanity_bounds(raw: Any) -> dict[str, tuple[float, float]]:
    """Normalize skill/campaign sanity_bounds into (lo, hi) tuples."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, tuple[float, float]] = {}
    for key, val in raw.items():
        if isinstance(val, (list, tuple)) and len(val) == 2:
            try:
                out[str(key)] = (float(val[0]), float(val[1]))
            except (TypeError, ValueError):
                continue
    return out


def propose_campaign_budgets(nl: str, *, wall_hours: float | None = None) -> dict[str, float | int]:
    """Campaign-level budgets (runs / llm_calls / wall) for experiment skill config."""
    out = dict(DEFAULT_CAMPAIGN_BUDGETS)
    text = nl.lower()
    wall = wall_hours if wall_hours is not None else float(out["max_wall_hours"])

    m = re.search(r"(\d+)\s*天", nl)
    if m:
        wall = float(int(m.group(1)) * 24)
    elif re.search(r"(\d+)\s*小时", nl):
        m = re.search(r"(\d+)\s*小时", nl)
        if m:
            wall = float(int(m.group(1)))
    elif re.search(r"长跑|long\s*run|后台", nl, re.I):
        wall = float(DEFAULT_CAMPAIGN_BUDGETS["max_wall_hours"])

    out["max_wall_hours"] = wall

    m = re.search(r"max[_\s-]?runs?\s*[:=]?\s*(\d+)", text)
    if m:
        out["max_runs"] = int(m.group(1))
    m = re.search(r"max[_\s-]?llm[_\s-]?calls?\s*[:=]?\s*(\d+)", text)
    if m:
        out["max_llm_calls"] = int(m.group(1))
    elif wall >= 72:
        out["max_llm_calls"] = max(int(out["max_llm_calls"]), int(wall * 4))

    if wall >= 72 and not re.search(r"max[_\s-]?runs?\s*[:=]?\s*\d+", text):
        out["max_runs"] = max(int(out["max_runs"]), int(wall * 0.8))

    return out


def merge_hardware(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    hw = dict(DEFAULT_HARDWARE)
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                hw[k] = v
    return hw
