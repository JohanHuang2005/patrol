"""Campaign stop budgets — human-owned, frozen for the life of a campaign run."""

from __future__ import annotations

from patrol.campaign import Budgets, CampaignSpec
from patrol.state import CampaignState


def freeze_budgets_from_spec(spec: CampaignSpec) -> dict[str, float | int]:
    return {
        "max_runs": int(spec.budgets.max_runs),
        "max_llm_calls": int(spec.budgets.max_llm_calls),
        "max_wall_hours": float(spec.budgets.max_wall_hours),
    }


def ensure_frozen_budgets(state: CampaignState, spec: CampaignSpec) -> bool:
    """Freeze yaml budgets into state on first touch. Returns True if newly frozen."""
    if state.frozen_budgets:
        return False
    state.frozen_budgets = freeze_budgets_from_spec(spec)
    return True


def effective_budgets(state: CampaignState, spec: CampaignSpec) -> Budgets:
    """Budgets used for enqueue/launch/stop. Ignores later campaign YAML edits."""
    ensure_frozen_budgets(state, spec)
    assert state.frozen_budgets is not None
    raw = state.frozen_budgets
    return Budgets(
        max_runs=int(raw.get("max_runs", spec.budgets.max_runs)),
        max_llm_calls=int(raw.get("max_llm_calls", spec.budgets.max_llm_calls)),
        max_wall_hours=float(raw.get("max_wall_hours", spec.budgets.max_wall_hours)),
    )
