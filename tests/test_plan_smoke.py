"""Smoke tests for skill registry and NL plan flow."""

from __future__ import annotations

from pathlib import Path

from aea.plan import plan_approve, plan_revise, plan_start
from aea.report_final import generate_report
from aea.runtime import run_session_tick
from aea.skills import list_skills, suggest_skills


def test_skills_registered():
    names = {s.name for s in list_skills()}
    assert "experiment" in names
    assert "upload" in names


def test_suggest_upload():
    picked = suggest_skills("每隔一小时上传文件到服务器")
    assert picked[0][0] == "upload"


def test_suggest_experiment():
    picked = suggest_skills("监督实验训练调参 gpu metric")
    assert picked[0][0] == "experiment"


def test_plan_upload_flow(tmp_path: Path, monkeypatch):
    # Use repo root as aea root so SessionStore writes under records/ — instead
    # point records via monkeypatching SessionStore.root usage with a temp root
    # that looks like a repo (needs scripts/aea.sh + .pi for project_root helpers,
    # but plan_start only needs a writable root).
    root = tmp_path
    (root / "scripts").mkdir()
    (root / "scripts" / "aea.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    src = root / "payload.txt"
    src.write_text("demo", encoding="utf-8")
    dest = root / "incoming"
    dest.mkdir()

    store = plan_start(
        root,
        f"每 5 分钟把 {src} 上传到 {dest}/ ，本地 mock",
        skills=["upload"],
    )
    assert store.load_meta().status == "drafting"
    plan_revise(store, f"改成每 2 分钟上传 {src} 到 {dest}/")
    plan_approve(store)
    assert store.load_meta().status == "approved"

    result = run_session_tick(store, invoke_pi=False)
    assert result["status"] == "running"
    assert any(a.get("ok") for a in result["actions"] if a.get("action") == "upload_once")
    assert (dest / "payload.txt").exists()

    out = generate_report(store)
    assert Path(out["report_md"]).exists()
    assert store.transcript_path.exists()
    assert any((store.dir / "changes").glob("*.json"))
