from __future__ import annotations

import os

from patrol.env import env_get
import time
from pathlib import Path
from typing import Any

from patrol.budgets import effective_budgets
from patrol.campaign import CampaignSpec, LaunchBlock
from patrol.events import append_journal
from patrol.explore import (
    DIRECTION_FAIL_LIMIT,
    check_sanity,
    direction_exhausted,
    direction_key,
    reference_metric,
)
from patrol.gpu import resolve_gpu_allowlist
from patrol.guardrails import filter_whitelist_overrides
from patrol.naming import explore_variant
from patrol.queue import cancel_queued_run, enqueue_launch, pending_queue_count
from patrol.state import CampaignState, RunRecord
from patrol.timefmt import format_cst


def max_queue_depth(spec: CampaignSpec) -> int:
    """Max pending queued launches before enqueue backpressure."""
    return max_queue_depth_for_gpus(spec.gpus, hardware=spec.hardware)


def _as_hardware(hardware: Any) -> Any:
    if hardware is None:
        return None
    if isinstance(hardware, dict):
        from patrol.campaign import HardwareConfig

        return HardwareConfig.from_dict(hardware)
    return hardware


def max_queue_depth_for_gpus(
    gpus: list[int] | None = None,
    *,
    hardware: Any = None,
    max_queue_depth: int | None = None,
) -> int:
    raw = env_get("PATROL_MAX_QUEUE_DEPTH")
    if raw is not None and str(raw).strip():
        try:
            return max(1, int(str(raw).strip()))
        except ValueError:
            pass
    hw = _as_hardware(hardware)
    # Prefer explicit skill/campaign hardware.max_queue_depth
    cap = max_queue_depth
    if cap is None and hw is not None:
        cap = getattr(hw, "max_queue_depth", None)
    if cap is not None:
        try:
            return max(1, int(cap))
        except (TypeError, ValueError):
            pass
    # Explicit GPU list → plan capacity from that count (do not depend on live
    # nvidia-smi / other-user filtering; those only matter at launch time).
    if gpus:
        slots = len(gpus)
    else:
        slots = len(resolve_gpu_allowlist(gpus, hardware=hw)) or 1
    return max(2, slots * 2)


def queue_allows_enqueue(state: CampaignState, spec: CampaignSpec) -> tuple[bool, str | None]:
    depth = pending_queue_count(state)
    cap = max_queue_depth(spec)
    if depth >= cap:
        return False, f"queue_backpressure:{depth}/{cap}"
    return True, None


def budget_allows_launch(state: CampaignState, spec: CampaignSpec) -> tuple[bool, str | None]:
    budgets = effective_budgets(state, spec)
    if state.stopped:
        return False, state.stopped_reason or "stopped"
    if state.launched_runs >= budgets.max_runs:
        return False, "max_runs"
    wall_h = (time.time() - state.started_at) / 3600.0
    if wall_h >= budgets.max_wall_hours:
        return False, "max_wall_hours"
    return True, None


def budget_allows_enqueue(state: CampaignState, spec: CampaignSpec) -> tuple[bool, str | None]:
    budgets = effective_budgets(state, spec)
    if state.llm_calls >= budgets.max_llm_calls:
        return False, "max_llm_calls"
    return budget_allows_launch(state, spec)


def maybe_stop(state: CampaignState, spec: CampaignSpec) -> None:
    if state.stopped:
        return
    budgets = effective_budgets(state, spec)
    wall_h = (time.time() - state.started_at) / 3600.0
    if wall_h >= budgets.max_wall_hours:
        state.stopped = True
        state.stopped_reason = "max_wall_hours"


def _log_decision(decisions_path: Path, row: dict[str, Any]) -> None:
    """Append a trial event to journal.jsonl (decisions_path kept for call-site compat)."""
    row = {**row, "ts": row.get("ts") or time.time()}
    row.setdefault("ts_cst", format_cst(float(row["ts"])))
    session_dir = decisions_path.parent
    try:
        append_journal(
            session_dir,
            kind="trial",
            payload={k: v for k, v in row.items() if k not in ("ts", "ts_cst", "ts_iso")},
            ts=float(row["ts"]),
        )
    except OSError:
        pass


def enqueue_from_pi(
    *,
    state: CampaignState,
    spec: CampaignSpec,
    from_run_id: str,
    overrides: list[str],
    hypothesis: str,
    decisions_path: Path,
) -> RunRecord | None:
    """Pi skill path: apply whitelist overrides and enqueue a child run."""
    ok, reason = budget_allows_enqueue(state, spec)
    if not ok:
        _log_decision(
            decisions_path,
            {
                "run_id": from_run_id,
                "action": "skip",
                "reason": reason,
                "backend": "pi",
            },
        )
        return None

    ok, reason = queue_allows_enqueue(state, spec)
    if not ok:
        _log_decision(
            decisions_path,
            {
                "run_id": from_run_id,
                "action": "skip",
                "reason": reason,
                "hint": "wait for queued runs to launch or finish before enqueueing more",
                "backend": "pi",
            },
        )
        return None

    rec = state.runs.get(from_run_id)
    if rec is None:
        raise ValueError(f"unknown from_run_id: {from_run_id}")

    base = LaunchBlock.from_dict(rec.launch) if rec.launch else _default_block_from_attach(rec, spec)
    allowed = filter_whitelist_overrides(overrides, spec.explore.whitelist)
    if not allowed:
        _log_decision(
            decisions_path,
            {
                "run_id": from_run_id,
                "action": "reject",
                "reason": "no_whitelist_overrides",
                "overrides": overrides,
                "backend": "pi",
            },
        )
        return None

    sanity = check_sanity(allowed, bounds=spec.sanity_bounds or None)
    if sanity:
        _log_decision(
            decisions_path,
            {
                "run_id": from_run_id,
                "action": "reject",
                "reason": sanity,
                "overrides": allowed,
                "hint": "absurd value rejected; pick a sane override within typical training ranges",
                "backend": "pi",
            },
        )
        return None

    direction = direction_key(allowed)

    if direction_exhausted(state, direction):
        _log_decision(
            decisions_path,
            {
                "run_id": from_run_id,
                "action": "skip",
                "reason": "direction_exhausted",
                "direction": direction,
                "limit": DIRECTION_FAIL_LIMIT,
                "overrides": allowed,
                "hint": (
                    f"direction `{direction}` worsened primary metric "
                    f"≥{DIRECTION_FAIL_LIMIT} times in a row — change knobs / logic"
                ),
                "backend": "pi",
            },
        )
        return None

    # Allow multiple children from one parent when explore overrides differ.
    # Only skip exact duplicate explore sets (same parent + same whitelist knobs).
    if any(
        r.explored_from == from_run_id
        and r.status in ("queued", "running", "done")
        and _child_has_explore_overrides(r, allowed)
        for r in state.runs.values()
    ):
        _log_decision(
            decisions_path,
            {
                "run_id": from_run_id,
                "action": "skip",
                "reason": "already_explored",
                "overrides": allowed,
                "backend": "pi",
            },
        )
        return None

    cap = int(getattr(spec.explore, "max_new_variants_per_tick", 0) or 0)
    already = int(getattr(state, "variants_this_tick", 0) or 0)
    if cap > 0 and already >= cap:
        _log_decision(
            decisions_path,
            {
                "run_id": from_run_id,
                "action": "skip",
                "reason": "max_new_variants_per_tick",
                "limit": cap,
                "variants_this_tick": already,
                "overrides": allowed,
                "hint": f"already enqueued {already}/{cap} variants this tick — wait for next wake",
                "backend": "pi",
            },
        )
        return None

    new_block = LaunchBlock.from_dict(base.to_dict())
    # Single-factor vs seed/defaults: do not inherit parent overrides.
    new_block.overrides = list(allowed)
    new_block.variant = explore_variant(allowed, salt=from_run_id)
    new_block.tags = list(dict.fromkeys([*(base.tags or []), "patrol-explore", "pi"]))

    ref = reference_metric(state, spec)
    child = enqueue_launch(
        state,
        new_block,
        label=f"explore_from:{rec.label}",
        explored_from=from_run_id,
    )
    child.explore_direction = direction
    child.reference_metric = ref
    state.llm_calls += 1
    state.variants_this_tick = already + 1
    _log_decision(
        decisions_path,
        {
            "run_id": from_run_id,
            "trigger": "pi_enqueue",
            "backend": "pi",
            "hypothesis": hypothesis,
            "overrides": allowed,
            "direction": direction,
            "reference_metric": ref,
            "action": "enqueue",
            "child_run_id": child.run_id,
        },
    )
    rec.next_action = f"enqueued:{child.run_id}"
    return child


def cancel_queued_from_pi(
    *,
    state: CampaignState,
    run_id: str,
    reason: str,
    decisions_path: Path,
) -> RunRecord | None:
    """Cancel a queued run. Running / quiet / done jobs are left untouched."""
    rec = state.runs.get(run_id)
    if rec is None:
        raise ValueError(f"unknown run_id: {run_id}")
    if rec.status != "queued":
        _log_decision(
            decisions_path,
            {
                "run_id": run_id,
                "action": "skip",
                "reason": "not_queued",
                "status": rec.status,
                "hint": "patrol_queue_cancel only applies to queued runs; never kills running",
                "backend": "pi",
            },
        )
        return None
    cancel_queued_run(state, rec, reason=reason or "cancelled_by_pi")
    _log_decision(
        decisions_path,
        {
            "run_id": run_id,
            "action": "cancel",
            "reason": rec.terminal_reason,
            "backend": "pi",
        },
    )
    return rec


def _child_has_explore_overrides(rec: RunRecord, allowed: list[str]) -> bool:
    """True if child's launch overrides already contain the same explore knobs."""
    launch = rec.launch or {}
    have: dict[str, str] = {}
    for line in launch.get("overrides") or []:
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        have[k.strip()] = v.strip()
    for line in allowed:
        k, v = line.split("=", 1)
        if have.get(k.strip()) != v.strip():
            return False
    return bool(allowed)


def _default_block_from_attach(rec: RunRecord, spec: CampaignSpec) -> LaunchBlock:
    if spec.explore_template is not None:
        return LaunchBlock.from_dict(spec.explore_template.to_dict())
    if spec.seed_queue:
        return LaunchBlock.from_dict(spec.seed_queue[0].to_dict())
    raise ValueError(
        f"cannot explore attach run {rec.run_id}: set campaign.explore_template or seed_queue"
    )
