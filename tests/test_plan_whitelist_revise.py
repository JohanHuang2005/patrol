"""Tests for running-session whitelist expansion via plan_revise."""

from __future__ import annotations

from pathlib import Path

import yaml

from aea.plan import plan_approve, plan_revise, plan_start
from aea.session import SessionMeta


def _setup_toy(root: Path) -> None:
    (root / "scripts").mkdir()
    (root / "scripts" / "aea.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    proj = root / "examples" / "toy_project"
    proj.mkdir(parents=True)
    (proj / "aea.project.yaml").write_text(
        yaml.safe_dump(
            {
                "aea_version": 1,
                "name": "toy",
                "primary_metric": "score",
                "whitelist": ["lr", "width", "steps"],
                "launch": {"command": ["echo", "hi"]},
            }
        ),
        encoding="utf-8",
    )


def test_running_revise_expands_whitelist(tmp_path: Path):
    _setup_toy(tmp_path)
    store = plan_start(
        tmp_path,
        "监督 examples/toy_project，提高 score，只调 lr",
        skills=["experiment"],
    )
    plan_approve(store)
    meta = store.load_meta()
    assert meta is not None
    meta.status = "running"
    store.save_meta(meta)

    prev_wl = store.load_plan().skills[0].config["whitelist"]
    assert prev_wl == ["lr"]

    plan_revise(store, "也探索 width 参数")
    new_wl = store.load_plan().skills[0].config["whitelist"]
    assert "width" in new_wl
    assert store.load_meta().status == "running"

    changes = list((store.dir / "changes").glob("*.json"))
    kinds = []
    for p in changes:
        import json

        kinds.append(json.loads(p.read_text(encoding="utf-8")).get("kind"))
    assert "whitelist_expand" in kinds
