from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from aea.campaign import CampaignSpec, LaunchBlock
from aea.budgets import effective_budgets
from aea.queue import append_jsonl, enqueue_launch
from aea.state import CampaignState, RunRecord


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
        append_jsonl(
            decisions_path,
            {
                "ts": time.time(),
                "run_id": from_run_id,
                "action": "skip",
                "reason": reason,
                "backend": "pi",
            },
        )
        return None

    rec = state.runs.get(from_run_id)
    if rec is None:
        raise ValueError(f"unknown from_run_id: {from_run_id}")

    if any(r.explored_from == from_run_id and r.status in ("queued", "running", "done") for r in state.runs.values()):
        append_jsonl(
            decisions_path,
            {
                "ts": time.time(),
                "run_id": from_run_id,
                "action": "skip",
                "reason": "already_explored",
                "backend": "pi",
            },
        )
        return None

    base = LaunchBlock.from_dict(rec.launch) if rec.launch else _default_block_from_attach(rec, spec)
    allowed = _filter_whitelist(overrides, spec.explore.whitelist)
    if not allowed:
        append_jsonl(
            decisions_path,
            {
                "ts": time.time(),
                "run_id": from_run_id,
                "action": "reject",
                "reason": "no_whitelist_overrides",
                "overrides": overrides,
                "backend": "pi",
            },
        )
        return None

    new_block = LaunchBlock.from_dict(base.to_dict())
    new_block.overrides = _merge_overrides(new_block.overrides, allowed)
    new_block.variant = f"{base.variant}_e{int(time.time()) % 100000}"
    new_block.tags = list(dict.fromkeys([*(base.tags or []), "aea-explore", "pi"]))

    child = enqueue_launch(
        state,
        new_block,
        label=f"explore_from:{rec.label}",
        explored_from=from_run_id,
    )
    state.llm_calls += 1
    append_jsonl(
        decisions_path,
        {
            "ts": time.time(),
            "run_id": from_run_id,
            "trigger": "pi_enqueue",
            "backend": "pi",
            "hypothesis": hypothesis,
            "overrides": allowed,
            "action": "enqueue",
            "child_run_id": child.run_id,
        },
    )
    rec.next_action = f"enqueued:{child.run_id}"
    return child


def _filter_whitelist(overrides: list[str], whitelist: list[str]) -> list[str]:
    allowed: list[str] = []
    for line in overrides:
        line = line.strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if k in whitelist:
            allowed.append(f"{k}={v}")
    return allowed


def _merge_overrides(base: list[str], new: list[str]) -> list[str]:
    m: dict[str, str] = {}
    for line in [*(base or []), *(new or [])]:
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        m[k.strip()] = v.strip()
    return [f"{k}={v}" for k, v in m.items()]


def _default_block_from_attach(rec: RunRecord, spec: CampaignSpec) -> LaunchBlock:
    if spec.explore_template is not None:
        return LaunchBlock.from_dict(spec.explore_template.to_dict())
    if spec.seed_queue:
        return LaunchBlock.from_dict(spec.seed_queue[0].to_dict())
    raise ValueError(
        f"cannot explore attach run {rec.run_id}: set campaign.explore_template or seed_queue"
    )
