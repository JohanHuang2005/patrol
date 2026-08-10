"""Smoke tests for skill registry and NL plan flow (new path only)."""

from __future__ import annotations

from pathlib import Path

from patrol.plan import plan_approve, plan_revise, plan_start
from patrol.report_final import generate_report
from patrol.runtime import run_session_tick
from patrol.skills import list_skills, suggest_skills


def test_skills_registered():
    names = {s.name for s in list_skills()}
    assert "experiment" in names
    assert "download" in names
    assert "upload" not in names
    assert (Path(__file__).resolve().parents[1] / "src/patrol/skills/experiment/SKILL.md").exists()


def test_suggest_download():
    assert suggest_skills("把服务器上的模型下载到桌面 scp")[0][0] == "download"


def test_suggest_experiment():
    assert suggest_skills("监督实验训练调参 gpu metric")[0][0] == "experiment"


def test_experiment_plan_proposes_whitelist(tmp_path: Path):
    root = tmp_path
    (root / "scripts").mkdir()
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    # minimal toy project contract
    proj = root / "examples" / "toy_project"
    proj.mkdir(parents=True)
    (proj / "patrol.project.yaml").write_text(
        "patrol_version: 1\nname: toy\nprimary_metric: score\nhigher_is_better: true\n"
        "whitelist: [lr, width, steps]\nlaunch:\n  command: [echo, hi]\n",
        encoding="utf-8",
    )
    store = plan_start(
        root,
        "监督 examples/toy_project，提高 score，只调学习率，每 5 分钟，gpu 0",
        skills=["experiment"],
        project_root="examples/toy_project",
    )
    plan = store.load_plan()
    assert plan is not None
    exp = plan.skills[0]
    assert exp.name == "experiment"
    assert "lr" in exp.config["whitelist"]
    assert exp.config["objective"]["primary_metric"] == "score"
    md = store.render_plan_md()
    assert "whitelist" in md
    assert "请人确认" in md
    assert store.session_path.exists()
    assert not (store.dir / "plan.json").exists()
    assert not (store.dir / "meta.json").exists()


def test_plan_download_flow(tmp_path: Path):
    root = tmp_path
    (root / "scripts").mkdir()
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    src = root / "payload.txt"
    src.write_text("demo", encoding="utf-8")
    dest = root / "incoming"
    dest.mkdir()

    store = plan_start(
        root,
        f"每 5 分钟把 {src} 下载到 {dest}/ ，本地 mock",
        skills=["download"],
    )
    plan_revise(store, f"改成每 2 分钟下载 {src} 到 {dest}/")
    plan_approve(store)
    result = run_session_tick(store, invoke_pi=False)
    assert any(a.get("ok") for a in result["actions"] if a.get("action") == "download_once")
    assert (dest / "payload.txt").exists()
    out = generate_report(store)
    assert Path(out["report_md"]).exists()
