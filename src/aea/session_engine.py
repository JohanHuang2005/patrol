"""Helpers to open an Engine bound to a session's campaign skill config."""

from __future__ import annotations

from typing import Any

from aea.engine import Engine
from aea.session import SessionStore
from aea.skills import plan_skill_ref
from aea.skills.base import CAP_CAMPAIGN
from aea.skills.experiment.skill import build_campaign_spec


def experiment_config(store: SessionStore) -> dict[str, Any]:
    plan = store.load_plan()
    if plan is None:
        raise RuntimeError("session missing plan")
    ref = plan_skill_ref(plan, CAP_CAMPAIGN)
    if ref is None:
        raise RuntimeError("session has no campaign skill")
    return dict(ref.config or {})


def engine_for_session(store: SessionStore) -> Engine:
    cfg = experiment_config(store)
    spec = build_campaign_spec(store, cfg)
    return Engine(spec, store.root)
