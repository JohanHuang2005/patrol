"""Tests for drain detection and notify dispatch."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from patrol.notify import (
    already_notified,
    dispatch_notify,
    is_drained,
    notify_send_if_drained,
    notify_status,
    notify_test,
    watch_until_drained,
    workloads_active,
)
from patrol.session import SessionMeta, SessionStore
from patrol.state import CampaignState, RunRecord, StateStore


def _store_with_runtime(tmp_path: Path, *, status: str = "stopped", runs: dict | None = None) -> SessionStore:
    root = tmp_path
    (root / "scripts").mkdir(exist_ok=True)
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir(exist_ok=True)
    sid = "sess-notify-test"
    store = SessionStore(root, sid)
    store.ensure()
    meta = SessionMeta(session_id=sid, status=status, created_at=1.0, updated_at=1.0)
    if status == "stopped":
        meta.stopped_reason = "daemon_stop"
        (store.dir / "STOP").write_text("1", encoding="utf-8")
    store.save_meta(meta)
    # minimal session.json so open works
    store._write_session_doc(
        {
            "session_id": sid,
            "records_mode": "normal",
            "status": status,
            "created_at": 1.0,
            "updated_at": 1.0,
            "intent": {},
            "skills": [],
            "schedule": {},
            "budgets": {},
        }
    )
    state = CampaignState(name="t", started_at=1.0, runs=runs or {})
    StateStore(store.runtime_path).save(state)
    return store


def test_workloads_active_and_drained(tmp_path: Path):
    running = RunRecord(run_id="r1", status="running", label="r1")
    done = RunRecord(run_id="r2", status="done", label="r2")
    store = _store_with_runtime(tmp_path, runs={"r1": running, "r2": done})
    st = StateStore(store.runtime_path).load()
    assert len(workloads_active(st)) == 1
    assert not is_drained(store)

    st.runs["r1"].status = "done"
    StateStore(store.runtime_path).save(st)
    assert is_drained(store)


def test_queued_does_not_block_drain_after_stop(tmp_path: Path):
    queued = RunRecord(run_id="q1", status="queued", label="q1")
    done = RunRecord(run_id="d1", status="done", label="d1")
    store = _store_with_runtime(tmp_path, runs={"q1": queued, "d1": done})
    assert is_drained(store)


def test_dispatch_idempotent_and_webhook(tmp_path: Path, monkeypatch):
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            received.append(json.loads(body.decode("utf-8")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *_args):  # noqa: D401
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("PATROL_NOTIFY_WEBHOOK_URL", f"http://127.0.0.1:{port}/hook")
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    inbox = tmp_path / "inbox.jsonl"
    monkeypatch.setenv("PATROL_NOTIFY_FILE", str(inbox))

    done = RunRecord(run_id="d1", status="done", label="d1")
    store = _store_with_runtime(tmp_path, runs={"d1": done})
    out1 = dispatch_notify(store)
    assert out1["ok"]
    assert already_notified(store)
    assert len(received) == 1
    assert received[0]["kind"] == "workloads_drained"
    assert inbox.exists()
    assert "workloads_drained" in inbox.read_text(encoding="utf-8")

    out2 = dispatch_notify(store)
    assert out2.get("skipped")
    assert len(received) == 1

    out3 = dispatch_notify(store, force=True)
    assert not out3.get("skipped")
    assert len(received) == 2
    server.shutdown()


def test_file_inbox_without_webhook(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    inbox = tmp_path / "mentor_inbox.jsonl"
    monkeypatch.setenv("PATROL_NOTIFY_FILE", str(inbox))
    done = RunRecord(run_id="d1", status="done", label="d1")
    store = _store_with_runtime(tmp_path, runs={"d1": done})
    out = dispatch_notify(store)
    assert out["ok"]
    file_ch = next(c for c in out["channels"] if c["channel"] == "file")
    assert file_ch["ok"]
    lines = inbox.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["kind"] == "workloads_drained"


def test_notify_send_requires_drain(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    monkeypatch.setenv("PATROL_NOTIFY_FILE", "0")
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    running = RunRecord(run_id="r1", status="running", label="r1")
    store = _store_with_runtime(tmp_path, runs={"r1": running})
    out = notify_send_if_drained(store, refresh=False)
    assert out["ok"] is False
    assert out["reason"] == "not_drained"


def test_watch_until_drained(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    monkeypatch.setenv("PATROL_NOTIFY_FILE", str(tmp_path / "inbox.jsonl"))
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    running = RunRecord(run_id="r1", status="running", label="r1")
    store = _store_with_runtime(tmp_path, runs={"r1": running})

    def flip():
        import time

        time.sleep(0.3)
        st = StateStore(store.runtime_path).load()
        assert st is not None
        st.runs["r1"].status = "done"
        StateStore(store.runtime_path).save(st)

    threading.Thread(target=flip, daemon=True).start()
    out = watch_until_drained(store, poll_sec=0.1, timeout_sec=5.0)
    assert out["ok"]
    assert out["drained"]
    assert already_notified(store)
    st = notify_status(store)
    assert st["drained"]
    assert st["already_notified"]


def test_notify_test_no_session(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    monkeypatch.setenv("PATROL_NOTIFY_FILE", str(tmp_path / "inbox.jsonl"))
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("PATROL_NOTIFY_TEAMS_WEBHOOK_URL", raising=False)
    out = notify_test(None, message="hello")
    assert "payload" in out
    assert out["payload"]["kind"] == "notify_test"
    file_ch = next(c for c in out["channels"] if c["channel"] == "file")
    assert file_ch["ok"]


def test_teams_webhook_body_text_and_card(monkeypatch):
    from patrol.notify import teams_webhook_body

    payload = {
        "kind": "workloads_drained",
        "session_id": "sess-1",
        "summary": "all done",
        "session_status": "stopped",
        "total_runs": 3,
        "active_run_ids": [],
        "ts_cst": "2026-08-12 12:00:00 CST",
    }
    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_FORMAT", "text")
    body = teams_webhook_body(payload)
    assert "text" in body
    assert "workloads_drained" in body["text"]

    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_FORMAT", "messagecard")
    card = teams_webhook_body(payload)
    assert card["@type"] == "MessageCard"
    assert card["title"] == "patrol · workloads_drained"
    assert any(f["name"] == "Session" and f["value"] == "sess-1" for f in card["sections"][0]["facts"])

    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_FORMAT", "adaptive")
    adaptive = teams_webhook_body(payload)
    assert adaptive["type"] == "message"
    assert adaptive["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert adaptive["attachments"][0]["content"]["type"] == "AdaptiveCard"


def test_teams_channel_posts(tmp_path: Path, monkeypatch):
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            received.append(json.loads(self.rfile.read(length)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"1")

        def log_message(self, *_args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_WEBHOOK_URL", f"http://127.0.0.1:{port}/teams")
    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_FORMAT", "text")
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    monkeypatch.setenv("PATROL_NOTIFY_FILE", "0")
    done = RunRecord(run_id="d1", status="done", label="d1")
    store = _store_with_runtime(tmp_path, runs={"d1": done})
    out = dispatch_notify(store)
    teams = next(c for c in out["channels"] if c["channel"] == "teams")
    assert teams["ok"]
    assert len(received) == 1
    assert "patrol · workloads_drained" in received[0]["text"]
    server.shutdown()
