"""Session-level default budgets (wakeup / wall).

Campaign / hardware / sanity defaults live in the experiment skill
(``patrol.skills.experiment.defaults``). This module only owns session schedule
budgets and lazily re-exports campaign budget helpers for backward compatibility.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from patrol.session import Plan

DEFAULT_SESSION_BUDGETS: dict[str, float | int] = {
    "max_wakeups": 1500,
    "max_agent_decisions": 1500,
    "max_wall_hours": 96.0,
    "max_failures": 40,
}


def _campaign_defaults_mod() -> Any:
    # Import submodule directly to avoid pulling skill plugins at import time.
    from patrol.skills.experiment import defaults as mod

    return mod


def __getattr__(name: str) -> Any:
    if name == "DEFAULT_CAMPAIGN_BUDGETS":
        return _campaign_defaults_mod().DEFAULT_CAMPAIGN_BUDGETS
    if name == "propose_campaign_budgets":
        return _campaign_defaults_mod().propose_campaign_budgets
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def propose_campaign_budgets(nl: str, *, wall_hours: float | None = None) -> dict[str, float | int]:
    return _campaign_defaults_mod().propose_campaign_budgets(nl, wall_hours=wall_hours)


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
