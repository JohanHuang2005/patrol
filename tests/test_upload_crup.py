"""Unit tests for CRUP resumable upload protocol."""

from __future__ import annotations

from pathlib import Path

from patrol.plan import plan_approve, plan_start
from patrol.report_final import generate_report
from patrol.runtime import run_session_tick
from patrol.skills.upload.protocol import (
    PHASE_DONE,
    PHASE_TRANSFER,
    file_sha256,
    run_crup_tick,
)
from patrol.skills.upload.transport import LocalTransport, TransportError


class FlakyTransport(LocalTransport):
    """Completes write_chunk then fails size() — link drop after bytes hit the wire."""

    def __init__(self, root: Path | None, *, fail_times: int) -> None:
        super().__init__(root)
        self.fail_times = fail_times
        self._fail_next_size = False
        self.calls = 0

    def write_chunk(self, path: str, offset: int, data: bytes) -> None:
        super().write_chunk(path, offset, data)
        self.calls += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            self._fail_next_size = True

    def size(self, path: str) -> int:
        if self._fail_next_size:
            self._fail_next_size = False
            raise TransportError(f"injected link drop after write #{self.calls}")
        return super().size(path)


def test_crup_local_completes_and_checksum(tmp_path: Path):
    src = tmp_path / "payload.bin"
    src.write_bytes(b"abcdefghij" * 1000)
    dest = tmp_path / "incoming" / "payload.bin"
    transport = LocalTransport()
    cfg = {
        "chunk_size": 1024,
        "window": 2,
        "phase": "idle",
        "acked_bytes": 0,
    }
    # Enough ticks to finish
    for _ in range(20):
        cfg, actions = run_crup_tick(cfg, src, transport, str(dest))
        if cfg.get("phase") == PHASE_DONE:
            break
    assert cfg["phase"] == PHASE_DONE
    assert dest.exists()
    assert file_sha256(dest) == file_sha256(src)
    assert any(a.get("action") == "upload_done" and a.get("ok") for a in actions)
    hist = cfg["stats"]["ack_history"]
    acks = [h["acked_bytes"] for h in hist]
    assert acks == sorted(acks)


def test_crup_resume_after_interrupt(tmp_path: Path):
    src = tmp_path / "big.bin"
    data = bytes([(i % 256) for i in range(50_000)])
    src.write_bytes(data)
    dest = tmp_path / "out" / "big.bin"
    partial = Path(str(dest) + ".crup.partial")
    transport = LocalTransport()
    cfg = {"chunk_size": 4096, "window": 1, "phase": "idle", "acked_bytes": 0}

    cfg, _ = run_crup_tick(cfg, src, transport, str(dest))
    assert cfg["phase"] == PHASE_TRANSFER
    # Simulate crash mid-transfer: keep partial + meta, drop in-memory acked progress reloaded from meta
    assert partial.exists()
    mid_acked = int(cfg["acked_bytes"])
    assert mid_acked > 0
    # Truncate un-acked tail beyond meta (already consistent); wipe session ack and re-handshake
    cfg_resume = {
        "chunk_size": 4096,
        "window": 1,
        "phase": "idle",
        "acked_bytes": 0,
        "file_sha256": None,
        "stats": cfg["stats"],
    }
    # Corrupt partial beyond acked to force reconcile
    with partial.open("ab") as f:
        f.write(b"\xff" * 100)

    cfg_resume, actions = run_crup_tick(cfg_resume, src, transport, str(dest))
    reconcile = [a for a in actions if a.get("action") == "crup_reconcile"]
    assert reconcile, "expected half-write reconcile on resume"
    assert reconcile[0]["acked_bytes"] == mid_acked
    assert reconcile[0]["meta_acked"] == mid_acked
    # Same tick may continue transferring past the reconciled point.
    assert cfg_resume["acked_bytes"] >= mid_acked

    for _ in range(40):
        cfg_resume, actions = run_crup_tick(cfg_resume, src, transport, str(dest))
        if cfg_resume.get("phase") == PHASE_DONE:
            break
    assert cfg_resume["phase"] == PHASE_DONE
    assert file_sha256(dest) == file_sha256(src)


def test_crup_retry_after_flaky_writes(tmp_path: Path):
    src = tmp_path / "x.bin"
    src.write_bytes(b"0123456789" * 800)
    dest = tmp_path / "d" / "x.bin"
    transport = FlakyTransport(None, fail_times=2)
    cfg = {"chunk_size": 512, "window": 2, "phase": "idle", "acked_bytes": 0}
    failed = False
    for _ in range(30):
        cfg, actions = run_crup_tick(cfg, src, transport, str(dest))
        if any(a.get("action") == "upload_failed" for a in actions):
            failed = True
        if cfg.get("phase") == PHASE_DONE:
            break
    assert failed
    assert cfg["phase"] == PHASE_DONE
    assert file_sha256(dest) == file_sha256(src)
    assert int(cfg["stats"].get("chunks_fail") or 0) >= 1
    assert int(cfg["stats"].get("retransmit_bytes") or 0) > 0


def test_crup_ack_monotonic_under_failures(tmp_path: Path):
    src = tmp_path / "m.bin"
    src.write_bytes(b"z" * 20_000)
    dest = tmp_path / "m" / "m.bin"
    transport = FlakyTransport(None, fail_times=3)
    cfg = {"chunk_size": 1024, "window": 2, "phase": "idle"}
    max_acked = 0
    for _ in range(40):
        cfg, _ = run_crup_tick(cfg, src, transport, str(dest))
        acked = int(cfg.get("acked_bytes") or 0)
        assert acked >= max_acked
        max_acked = acked
        if cfg.get("phase") == PHASE_DONE:
            break
    assert cfg["phase"] == PHASE_DONE


def test_plan_upload_resumable_mock_flow(tmp_path: Path):
    root = tmp_path
    (root / "scripts").mkdir()
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    src = root / "payload.bin"
    src.write_bytes(b"demo-data" * 100)
    dest = root / "incoming"
    dest.mkdir()

    store = plan_start(
        root,
        f"每 5 分钟把 {src} 断点续传到 {dest}/payload.bin ，本地 mock resumable chunk_size=64 window=2",
        skills=["upload"],
    )
    plan_approve(store)
    # Multiple ticks for small chunk size
    done = False
    for _ in range(30):
        result = run_session_tick(store, invoke_pi=False)
        if any(a.get("action") == "upload_done" and a.get("ok") for a in result["actions"]):
            done = True
            break
    assert done
    assert (dest / "payload.bin").exists()
    assert file_sha256(dest / "payload.bin") == file_sha256(src)
    out = generate_report(store)
    assert Path(out["report_md"]).exists()


def test_draft_prefers_resumable_for_remote():
    from patrol.skills.upload.skill import UploadSkill

    skill = UploadSkill()
    cfg = skill.draft_config(
        "每 20 秒把 /tmp/patrol_big.bin 断点续传到 alice@127.0.0.1:/tmp/incoming/patrol_big.bin resumable ssh_port=2222",
        {},
    )
    assert cfg["mode"] == "resumable"
    assert cfg["ssh_port"] == 2222
    assert cfg["src"] == "/tmp/patrol_big.bin"


def test_draft_scp_not_confused_by_crup_identity_path():
    from patrol.skills.upload.skill import UploadSkill

    skill = UploadSkill()
    cfg = skill.draft_config(
        "每 2 分钟把 /tmp/a.bin 用 scp 上传到 u@127.0.0.1:/tmp/a.bin "
        "ssh_identity=/tmp/id_ed25519_crup",
        {},
    )
    assert cfg["mode"] == "scp"
    assert cfg["ssh_opts"] == ["-i", "/tmp/id_ed25519_crup"]
