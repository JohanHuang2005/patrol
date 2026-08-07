"""Tests for guardrails module."""

from __future__ import annotations

from pathlib import Path

from patrol.guardrails import (
    apply_whitelist_expansion,
    apply_whitelist_expansion_to_plan,
    filter_whitelist_overrides,
    get_project_boundary,
    validate_overrides,
)
from patrol.session import Plan, SessionMeta, SessionStore, SkillRef


def test_apply_whitelist_expansion_subset():
    merged, errs = apply_whitelist_expansion(["lr"], ["width", "steps"], ["lr", "width", "steps"])
    assert errs == []
    assert merged == ["lr", "width", "steps"]


def test_apply_whitelist_expansion_rejects_outside():
    merged, errs = apply_whitelist_expansion(["lr"], ["epochs"], ["lr", "width"])
    assert "epochs" in errs[0]
    assert merged == ["lr"]


def test_get_project_boundary(tmp_path: Path):
    root = tmp_path
    (root / "scripts").mkdir()
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    proj = root / "examples" / "toy"
    proj.mkdir(parents=True)
    store = SessionStore.create(root, title_hint="g")
    meta = SessionMeta(session_id=store.session_id, status="running", created_at=1.0, updated_at=1.0)
    store.save_meta(meta)
    plan = Plan(
        goal="g",
        success_criteria="c",
        skills=[
            SkillRef(
                name="experiment",
                config={"project_root": "examples/toy", "whitelist": ["lr"]},
            )
        ],
    )
    store.save_plan(plan)
    boundary = get_project_boundary(store)
    assert boundary == (root / "examples" / "toy").resolve()


def test_apply_whitelist_expansion_to_plan():
    plan = Plan(
        goal="g",
        success_criteria="c",
        skills=[
            SkillRef(
                name="experiment",
                config={
                    "whitelist": ["lr"],
                    "project_whitelist_full": ["lr", "width"],
                },
            )
        ],
    )
    new_wl, errs = apply_whitelist_expansion_to_plan(plan, ["width"])
    assert errs == []
    assert new_wl == ["lr", "width"]


def test_validate_overrides_injection():
    allowed, reasons = validate_overrides(["lr=`whoami`"], ["lr"])
    assert allowed == []
    assert reasons
