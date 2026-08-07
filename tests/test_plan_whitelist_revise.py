"""Tests: after approve, human-reviewed fields are immutable via plan_revise."""

from __future__ import annotations

from pathlib import Path

import yaml

from patrol.events import iter_journal
from patrol.plan import plan_approve, plan_revise, plan_start


def _setup_toy(root: Path) -> None:
    (root / "scripts").mkdir()
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    proj = root / "examples" / "toy_project"
    proj.mkdir(parents=True)
    (proj / "patrol.project.yaml").write_text(
        yaml.safe_dump(
            {
                "patrol_version": 1,
                "name": "toy",
                "primary_metric": "score",
                "whitelist": ["lr", "width", "steps"],
                "launch": {"command": ["echo", "hi"]},
            }
        ),
        encoding="utf-8",
    )


def test_running_revise_cannot_change_whitelist(tmp_path: Path):
    _setup_toy(tmp_path)
    store = plan_start(
        tmp_path,
        "监督 examples/toy_project，提高 score，只调 lr，gpus=[0]",
        skills=["experiment"],
    )
    plan_approve(store)
    meta = store.load_meta()
    assert meta is not None
    meta.status = "running"
    store.save_meta(meta)

    plan_before = store.load_plan()
    assert plan_before is not None
    cfg_before = plan_before.skills[0].config
    prev_wl = list(cfg_before["whitelist"])
    assert prev_wl == ["lr"]
    prev_gpus = list(cfg_before.get("gpus") or [])
    prev_seed = dict(cfg_before.get("seed") or {})
    prev_obj = dict(cfg_before.get("objective") or {})

    plan_revise(store, "也探索 width 参数，gpus=[]，seed=99")
    plan_after = store.load_plan()
    assert plan_after is not None
    cfg = plan_after.skills[0].config
    assert cfg["whitelist"] == prev_wl
    assert list(cfg.get("gpus") or []) == prev_gpus
    assert dict(cfg.get("seed") or {}) == prev_seed
    assert dict(cfg.get("objective") or {}) == prev_obj
    assert store.load_meta().status == "running"

    kinds = [row.get("change_kind") for row in iter_journal(store.dir, kinds={"spec_revise"})]
    assert "whitelist_expand" not in kinds
    assert "locked_fields_ignored" in kinds


def test_approved_revise_keeps_status_and_spec(tmp_path: Path):
    _setup_toy(tmp_path)
    store = plan_start(
        tmp_path,
        "监督 examples/toy_project，提高 score，只调 lr，gpus=[1]",
        skills=["experiment"],
    )
    plan_approve(store)
    meta = store.load_meta()
    assert meta is not None
    assert meta.status == "approved"

    doc = store._load_session_doc() or {}
    assert doc.get("spec"), "approve must freeze spec"
    prev_wl = list(store.load_plan().skills[0].config["whitelist"])

    plan_revise(store, "也探索 width，并把 seed 改成 3")
    meta2 = store.load_meta()
    assert meta2 is not None
    assert meta2.status == "approved"
    doc2 = store._load_session_doc() or {}
    assert doc2.get("spec"), "revise must not clear frozen spec"
    assert store.load_plan().skills[0].config["whitelist"] == prev_wl
