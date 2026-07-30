"""Shared default budgets for long-running supervision tasks."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aea.session import Plan

# ~4 days background run: enough patrol wakeups @ 5–15 min and explore enqueue headroom.
DEFAULT_CAMPAIGN_BUDGETS: dict[str, float | int] = {
    "max_runs": 96,
    "max_llm_calls": 512,
    "max_wall_hours": 96.0,
}

DEFAULT_SESSION_BUDGETS: dict[str, float | int] = {
    "max_wakeups": 1500,
    "max_wall_hours": 96.0,
    "max_failures": 40,
}


def apply_nl_budget_hints(plan: Plan, nl: str) -> None:
    """Parse wall-time / budget phrases into plan.budgets and derive max_wakeups."""
    text = nl.lower()
    wall_h = float(plan.budgets.max_wall_hours or DEFAULT_SESSION_BUDGETS["max_wall_hours"])

    m = re.search(r"(\d+)\s*天", nl)
    if m:
        wall_h = float(int(m.group(1)) * 24)
    else:
        m = re.search(r"(\d+)\s*day", text)
        if m:
            wall_h = float(int(m.group(1)) * 24)
        else:
            m = re.search(r"(\d+)\s*小时", nl)
            if m:
                wall_h = float(int(m.group(1)))
            else:
                m = re.search(r"(\d+)\s*h(?:ours?)?\b", text)
                if m:
                    wall_h = float(int(m.group(1)))
                elif re.search(r"长跑|long\s*run|后台", nl, re.I):
                    wall_h = float(DEFAULT_SESSION_BUDGETS["max_wall_hours"])

    plan.budgets.max_wall_hours = wall_h

    interval = plan.schedule.current_interval_sec or plan.schedule.initial_interval_sec or 900
    plan.budgets.max_wakeups = max(
        int(DEFAULT_SESSION_BUDGETS["max_wakeups"]),
        int(wall_h * 3600 / max(interval, 60)) + 64,
    )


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
