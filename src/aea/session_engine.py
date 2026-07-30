"""Helpers to open an Engine bound to a session's experiment skill config."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aea.campaign import load_campaign
from aea.engine import Engine
from aea.session import SessionStore
from aea.skills.experiment.skill import _ensure_plan_campaign, _persist_exp_config


def experiment_config(store: SessionStore) -> dict[str, Any]:
    plan = store.load_plan()
    if plan is None:
        raise RuntimeError("session missing plan")
    for ref in plan.skills:
        if ref.name == "experiment":
            return dict(ref.config or {})
    raise RuntimeError("session has no experiment skill")


def engine_for_session(store: SessionStore) -> Engine:
    cfg = experiment_config(store)
    campaign_yaml = _ensure_plan_campaign(store, cfg)
    cfg["campaign_yaml"] = campaign_yaml
    _persist_exp_config(store, cfg)

    aea_root = store.root
    spec = load_campaign(Path(campaign_yaml))
    if spec.project_root and not Path(spec.project_root).is_absolute():
        spec.project_root = str((aea_root / spec.project_root).resolve())
    spec.report_dir = str(store.dir)
    spec.state_dir = str(store.dir)
    return Engine(spec, aea_root)
