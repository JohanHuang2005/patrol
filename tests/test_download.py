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

    watch = skill.draft_config("监控 /tmp/big.bin 拖拽下载 mode=watch，每 2 分钟", {})
    assert watch["mode"] == "watch"
    assert watch["src"] == "/tmp/big.bin"
    assert not skill.validate_config(watch)


def test_plan_download_watch_flow(tmp_path: Path):
    root = tmp_path
    (root / "scripts").mkdir()
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    src = root / "big.bin"
    src.write_bytes(b"x" * 1024)

    store = plan_start(
        root,
        f"每 1 分钟监控 {src} 拖拽下载 mode=watch",
        skills=["download"],
    )
    plan_approve(store)
    result = run_session_tick(store, invoke_pi=False)
    assert any(a.get("ok") and a.get("action") == "watch_src" for a in result["actions"])
    plan = store.load_plan()
    assert plan is not None
    assert plan.skills[0].config.get("last_status") in {"idle", "transferring", "done", "watching"}
    assert plan.skills[0].config.get("src_size_bytes") == 1024


def test_probe_transfer_progress(tmp_path: Path):
    import subprocess
    import sys
    import time

    from patrol.skills.download.skill import _probe_transfer

    src = tmp_path / "xfer.bin"
    src.write_bytes(b"y" * (1024 * 1024))
    # Hold an open fd and advance the offset without closing.
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time,sys; f=open(sys.argv[1],'rb'); f.read(200000); time.sleep(30)",
            str(src),
        ]
    )
    try:
        time.sleep(0.3)
        probe = _probe_transfer(src, src.stat().st_size)
        assert probe["readers"] >= 1
        assert probe["pid"] == holder.pid
        assert probe["pos"] is not None and int(probe["pos"]) >= 200000
    finally:
        holder.kill()
        holder.wait(timeout=5)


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
