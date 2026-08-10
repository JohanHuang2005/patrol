"""Smoke tests for download skill (mock/copy path)."""

from __future__ import annotations

from pathlib import Path

from patrol.plan import plan_approve, plan_revise, plan_start
from patrol.report_final import generate_report
from patrol.runtime import run_session_tick
from patrol.skills.download.skill import DownloadSkill


def test_download_draft_and_validate():
    skill = DownloadSkill()
    cfg = skill.draft_config(
        "把 /tmp/model.pt 下载到 user@127.0.0.1:~/Desktop/model.pt ，scp ssh_port=2222",
        {},
    )
    assert cfg["src"] == "/tmp/model.pt"
    assert cfg["mode"] == "scp"
    assert cfg["ssh_port"] == 2222
    assert "user@127.0.0.1" in cfg["dest"]
    assert not skill.validate_config(cfg)

    bad = {"src": "/x", "dest": "/local/out", "mode": "scp"}
    assert any("user@host" in e for e in skill.validate_config(bad))


def test_plan_download_mock_flow(tmp_path: Path):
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
    assert (dest / "payload.txt").read_text(encoding="utf-8") == "demo"
    out = generate_report(store)
    assert Path(out["report_md"]).exists()
