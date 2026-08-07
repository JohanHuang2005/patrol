"""Tests for post-approve hardware packing updates."""

from __future__ import annotations

from pathlib import Path

import yaml

from patrol.events import iter_journal
from patrol.hardware_update import update_hardware
from patrol.plan import plan_approve, plan_start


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


def test_update_hardware_after_approve_does_not_touch_whitelist(tmp_path: Path):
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

    before = store.load_plan().skills[0].config
    wl_before = list(before["whitelist"])
    gpus_before = list(before.get("gpus") or [])

    result = update_hardware(
        store,
        {"launch_reserve_mb": 768, "max_jobs_per_gpu": 4, "idle_min_free_mb": 2000},
    )
    assert result["ok"] is True
    assert result["hardware"]["launch_reserve_mb"] == 768
    assert result["hardware"]["max_jobs_per_gpu"] == 4
    assert result["hardware"]["idle_min_free_mb"] == 2000

    after = store.load_plan().skills[0].config
    assert after["whitelist"] == wl_before
    assert list(after.get("gpus") or []) == gpus_before
    assert after["hardware"]["max_jobs_per_gpu"] == 4

    kinds = [row.get("change_kind") for row in iter_journal(store.dir, kinds={"spec_revise"})]
    assert "hardware_update" in kinds


def test_update_hardware_rejects_unknown_keys(tmp_path: Path):
    _setup_toy(tmp_path)
    store = plan_start(
        tmp_path,
        "监督 examples/toy_project，提高 score，只调 lr",
        skills=["experiment"],
    )
    plan_approve(store)
    try:
        update_hardware(store, {"whitelist": ["lr"]})  # type: ignore[arg-type]
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "not updatable" in str(exc)
