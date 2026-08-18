"""Tests for drain detection and notify dispatch."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from patrol.notify import (
    already_notified,
    build_payload,
    dispatch_notify,
    is_drained,
    notify_after_tick_stop,
    notify_on_budget_stop,
    notify_send_if_drained,
    notify_status,
    notify_test,
    teams_webhook_body,
    watch_until_drained,
    workloads_active,
)
from patrol.session import SessionMeta, SessionStore, SkillRef
from patrol.skills.experiment.notify_enrich import best_run_summary, experiment_context
from patrol.state import CampaignState, MetricSnapshot, RunRecord, StateStore


def _store_with_runtime(
    tmp_path: Path,
    *,
    status: str = "stopped",
    runs: dict | None = None,
    session_extra: dict | None = None,
) -> SessionStore:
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
    doc = {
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
    if session_extra:
        doc.update(session_extra)
    store._write_session_doc(doc)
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


def test_budget_stop_notifies_even_if_not_drained(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    monkeypatch.setenv("PATROL_NOTIFY_FILE", str(tmp_path / "inbox.jsonl"))
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("PATROL_NOTIFY_TEAMS_WEBHOOK_URL", raising=False)

    running = RunRecord(run_id="r1", status="running", label="r1")
    store = _store_with_runtime(tmp_path, runs={"r1": running})
    meta = store.load_meta()
    assert meta is not None
    meta.stopped_reason = "max_wakeups"
    store.save_meta(meta)

    assert not is_drained(store)
    out = notify_on_budget_stop(store)
    assert out is not None
    assert out["ok"]
    assert not out.get("skipped")
    assert out["payload"]["kind"] == "max_wakeups"
    assert out["payload"]["stopped_reason"] == "max_wakeups"
    assert out["payload"]["active_run_ids"] == ["r1"]
    assert already_notified(store)
    inbox = (tmp_path / "inbox.jsonl").read_text(encoding="utf-8")
    assert "max_wakeups" in inbox

    again = notify_on_budget_stop(store)
    assert again is not None
    assert again.get("skipped")


def test_notify_after_tick_stop_uses_budget_path(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    monkeypatch.setenv("PATROL_NOTIFY_FILE", str(tmp_path / "inbox.jsonl"))
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("PATROL_NOTIFY_TEAMS_WEBHOOK_URL", raising=False)

    done = RunRecord(run_id="d1", status="done", label="d1")
    store = _store_with_runtime(tmp_path, runs={"d1": done})
    meta = store.load_meta()
    assert meta is not None
    meta.stopped_reason = "max_wall_hours"
    store.save_meta(meta)

    out = notify_after_tick_stop(store)
    assert out is not None
    assert out["payload"]["kind"] == "max_wall_hours"
    assert already_notified(store)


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
    payload = {
        "kind": "workloads_drained",
        "session_id": "sess-1",
        "summary": "all done",
        "session_status": "stopped",
        "total_runs": 3,
        "active_run_ids": [],
        "ts_cst": "2026-08-12 12:00:00 CST",
        "notify_facts": [
            {"name": "Experiment", "value": "toy_project / experiment"},
            {"name": "Goal", "value": "提高 score"},
            {"name": "Best", "value": "score=0 (baseline)"},
        ],
    }
    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_FORMAT", "text")
    body = teams_webhook_body(payload)
    assert "text" in body
    assert "workloads_drained" in body["text"]

    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_FORMAT", "messagecard")
    card = teams_webhook_body(payload)
    assert card["@type"] == "MessageCard"
    assert card["title"] == "patrol · workloads_drained"
    facts = card["sections"][0]["facts"]
    assert any(f["name"] == "Session" and f["value"] == "sess-1" for f in facts)
    assert any(f["name"] == "Experiment" and "toy_project" in f["value"] for f in facts)
    assert any(f["name"] == "Best" and "score=0" in f["value"] for f in facts)

    monkeypatch.setenv("PATROL_NOTIFY_TEAMS_FORMAT", "adaptive")
    adaptive = teams_webhook_body(payload)
    assert adaptive["type"] == "message"
    assert adaptive["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert adaptive["attachments"][0]["content"]["type"] == "AdaptiveCard"
    afacts = adaptive["attachments"][0]["content"]["body"][2]["facts"]
    assert any(f["title"] == "Goal" and "score" in f["value"] for f in afacts)


def test_build_payload_includes_experiment_and_best(tmp_path: Path):
    metric = MetricSnapshot(step=1, primary=0.8, best=0.9, final=0.8, updated_at=1.0, source="t")
    worse = MetricSnapshot(step=1, primary=0.1, best=0.2, final=0.1, updated_at=1.0, source="t")
    runs = {
        "base": RunRecord(run_id="base", status="done", label="baseline", metric=worse),
        "best": RunRecord(
            run_id="best",
            status="done",
            label="explore",
            metric=metric,
            launch={"overrides": ["lr=0.05"]},
        ),
    }
    store = _store_with_runtime(
        tmp_path,
        runs=runs,
        session_extra={
            "intent": {"goal": "监督 toy_project，提高 score，干跑"},
            "spec": {
                "experiment": {
                    "project_root": "/tmp/examples/toy_project",
                    "objective": {"primary_metric": "score", "higher_is_better": True},
                    "dry_launch": True,
                }
            },
            "skills": [{"name": "experiment", "config": {}}],
        },
    )
    ref = SkillRef(
        name="experiment",
        config={
            "project_root": "/tmp/examples/toy_project",
            "objective": {"primary_metric": "score", "higher_is_better": True},
            "dry_launch": True,
        },
    )
    ctx = experiment_context(store, ref)
    assert ctx["project"] == "toy_project"
    assert ctx["primary_metric"] == "score"
    assert ctx["dry_launch"] is True
    best = best_run_summary(StateStore(store.runtime_path).load(), primary_metric="score", higher_is_better=True)
    assert best is not None
    assert best["run_id"] == "best"
    assert "lr=0.05" in best["display"]

    payload = build_payload(store)
    assert payload["experiment"]["project"] == "toy_project"
    assert payload["best_run"]["run_id"] == "best"
    assert "toy_project" in payload["summary"]
    assert "best score=" in payload["summary"]
    assert any(f["name"] == "Best" for f in payload.get("notify_facts") or [])


def test_download_skill_does_not_inject_experiment_facts(tmp_path: Path):
    done = RunRecord(run_id="d1", status="done", label="d1")
    store = _store_with_runtime(
        tmp_path,
        runs={"d1": done},
        session_extra={
            "intent": {"goal": "download a file"},
            "spec": {"download": {"src": "/tmp/a.bin", "dest": "desktop", "mode": "mock"}},
            "skills": [{"name": "download", "config": {"src": "/tmp/a.bin", "mode": "mock"}}],
        },
    )
    payload = build_payload(store)
    assert "experiment" not in payload
    assert "best_run" not in payload
    assert not payload.get("notify_facts")
    assert "patrol session" in payload["summary"]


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
