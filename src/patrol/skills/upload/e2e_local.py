#!/usr/bin/env python3
"""Run CRUP vs scp localhost-SSH e2e with fault injection; write compare JSON.

Usage:
  python -m patrol.skills.upload.e2e_local

Requires: localhost SSH with BatchMode key (default ~/.ssh/id_ed25519_crup),
remote python3/sha256sum/truncate (Unix OpenSSH).
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from patrol.plan import plan_approve, plan_start
from patrol.runtime import run_session_tick
from patrol.session import SessionStore

ROOT = Path(__file__).resolve().parents[4]
KEY = str(Path.home() / ".ssh/id_ed25519_crup")
PAYLOAD = Path("/tmp/patrol_crup_e2e.bin")
INCOMING = Path("/tmp/incoming")
USER = Path.home().name


def patch_fast_schedule(store: SessionStore) -> None:
    doc = json.loads(store.session_path.read_text(encoding="utf-8"))
    sch = doc.setdefault("schedule", {})
    sch["min_interval_sec"] = 1
    sch["initial_interval_sec"] = 2
    sch["current_interval_sec"] = 2
    sch["next_wake_at"] = time.time()
    store.session_path.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _py_env() -> dict:
    import os

    env = dict(os.environ)
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def run_until_done(store: SessionStore, *, label: str, max_ticks: int = 100) -> dict:
    fault = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "patrol.skills.upload.fault_inject",
            "--interval",
            "1-3",
            "--mode",
            "kill-ssh-child",
            "--duration",
            "300",
        ],
        cwd=str(ROOT),
        stdout=sys.stdout,
        stderr=sys.stderr,
        env=_py_env(),
    )
    try:
        for i in range(max_ticks):
            result = run_session_tick(store, invoke_pi=False)
            plan = store.load_plan()
            cfg = next(s.config for s in plan.skills if s.name == "upload")
            phase = cfg.get("phase")
            status = cfg.get("last_status")
            acked = cfg.get("acked_bytes")
            actions = [a.get("action") for a in result.get("actions", [])]
            print(
                f"[{label}] tick={i + 1} phase={phase} status={status} "
                f"acked={acked} actions={actions}",
                flush=True,
            )
            if status == "ok" and (phase == "done" or cfg.get("mode") == "scp"):
                break
            time.sleep(0.15)
        else:
            print(f"[{label}] max ticks reached", flush=True)
    finally:
        fault.terminate()
        try:
            fault.wait(timeout=5)
        except subprocess.TimeoutExpired:
            fault.kill()

    subprocess.run(
        [
            sys.executable,
            "-m",
            "patrol.skills.upload.eval_session",
            str(store.dir),
        ],
        cwd=str(ROOT),
        check=False,
        env=_py_env(),
    )
    return json.loads((store.dir / "result_summary.json").read_text(encoding="utf-8"))


def main() -> int:
    import os

    os.environ.setdefault("PYTHONPATH", str(ROOT / "src"))
    INCOMING.mkdir(parents=True, exist_ok=True)
    for p in INCOMING.glob("patrol_*e2e*"):
        p.unlink(missing_ok=True)

    subprocess.check_call(
        ["dd", "if=/dev/urandom", f"of={PAYLOAD}", "bs=1M", "count=16", "status=none"]
    )
    src_sha = subprocess.check_output(["sha256sum", str(PAYLOAD)], text=True).split()[0]
    print("payload", PAYLOAD, "sha", src_sha, flush=True)

    crup_dest = f"{USER}@127.0.0.1:/tmp/incoming/patrol_crup_e2e.bin"
    store = plan_start(
        ROOT,
        f"每 2 分钟把 {PAYLOAD} 断点续传到 {crup_dest} resumable "
        f"chunk_size=1048576 window=2 ssh_identity={KEY}",
        skills=["upload"],
    )
    plan_approve(store)
    patch_fast_schedule(store)
    print("CRUP session", store.session_id, flush=True)
    crup_summary = run_until_done(store, label="crup")

    remote_sha = subprocess.check_output(
        [
            "ssh",
            "-i",
            KEY,
            "-o",
            "BatchMode=yes",
            "-o",
            "IdentitiesOnly=yes",
            f"{USER}@127.0.0.1",
            "sha256sum /tmp/incoming/patrol_crup_e2e.bin",
        ],
        text=True,
    ).split()[0]
    print("remote_sha", remote_sha, "match", remote_sha == src_sha, flush=True)

    scp_dest = f"{USER}@127.0.0.1:/tmp/incoming/patrol_scp_e2e.bin"
    store2 = plan_start(
        ROOT,
        f"每 2 分钟把 {PAYLOAD} 用 scp 上传到 {scp_dest} ssh_identity={KEY}",
        skills=["upload"],
    )
    plan_approve(store2)
    patch_fast_schedule(store2)
    print("SCP session", store2.session_id, flush=True)
    scp_summary = run_until_done(store2, label="scp", max_ticks=50)
    scp_remote_sha = subprocess.check_output(
        [
            "ssh",
            "-i",
            KEY,
            "-o",
            "BatchMode=yes",
            "-o",
            "IdentitiesOnly=yes",
            f"{USER}@127.0.0.1",
            "sha256sum /tmp/incoming/patrol_scp_e2e.bin",
        ],
        text=True,
    ).split()[0]

    compare = {
        "payload_sha256": src_sha,
        "crup": crup_summary,
        "scp": scp_summary,
        "crup_remote_sha_match": remote_sha == src_sha,
        "scp_remote_sha_match": scp_remote_sha == src_sha,
    }
    out = ROOT / "records" / "_upload_e2e_compare.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(compare, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Wrote", out, flush=True)
    print(
        "CRUP pass",
        crup_summary.get("pass"),
        "retransmit_ratio",
        crup_summary.get("retransmit_ratio"),
        flush=True,
    )
    print("SCP pass", scp_summary.get("pass"), flush=True)
    return 0 if crup_summary.get("pass") and remote_sha == src_sha else 1


if __name__ == "__main__":
    raise SystemExit(main())
