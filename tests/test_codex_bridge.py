import sys
import textwrap
import time
from pathlib import Path

import pytest
from patrol.codex_bridge import (
    CodexDelivery,
    CodexExec,
    CodexTarget,
    NotificationOutbox,
    deliver_next,
    publish_terminal_event,
    run_bridge_once,
)
from patrol.codex_bridge import (
    main as bridge_main,
)
from patrol.session import SessionMeta, SessionStore


def test_notification_event_is_durable_and_idempotent(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-test")
    report = store.dir / "report.md"
    outbox = NotificationOutbox(store)

    first = outbox.publish(
        kind="completed",
        summary="experiment reached its approved success criteria",
        report_path=report,
        dedupe_key="terminal",
    )
    second = outbox.publish(
        kind="completed",
        summary="experiment reached its approved success criteria",
        report_path=report,
        dedupe_key="terminal",
    )

    assert second == first
    assert outbox.pending_events() == [first]
    assert first.session_id == store.session_id
    assert first.kind == "completed"
    assert first.report_path == str(report.resolve())


class BusyCodex:
    def deliver(self, target: CodexTarget, prompt: str) -> CodexDelivery:
        return CodexDelivery(status="busy", detail="thread already has an active writer")


def test_busy_codex_thread_leaves_event_pending(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-busy")
    outbox = NotificationOutbox(store)
    event = outbox.publish(
        kind="needs_codex",
        summary="the task needs a human decision",
        report_path=store.dir / "report.md",
        dedupe_key="terminal",
    )
    target = outbox.bind_codex_thread("019ff4e0-e999-7801-8eb1-543ff668b486")

    result = deliver_next(outbox, BusyCodex())

    assert result.status == "busy"
    assert result.event_id == event.event_id
    assert outbox.pending_events() == [event]
    assert outbox.codex_target() == target


class SuccessfulCodex:
    def __init__(self) -> None:
        self.prompt = ""

    def deliver(self, target: CodexTarget, prompt: str) -> CodexDelivery:
        self.prompt = prompt
        return CodexDelivery(status="delivered")


def test_completed_delivery_records_receipt_and_removes_pending_event(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-delivered")
    outbox = NotificationOutbox(store)
    report = store.dir / "report.md"
    event = outbox.publish(
        kind="completed",
        summary="the experiment completed",
        report_path=report,
        dedupe_key="terminal",
    )
    outbox.bind_codex_thread("019ff4e0-e999-7801-8eb1-543ff668b486")
    codex = SuccessfulCodex()

    result = deliver_next(outbox, codex)

    assert result.status == "delivered"
    assert outbox.pending_events() == []
    assert event.event_id in codex.prompt
    assert str(report.resolve()) in codex.prompt


class UnavailableCodex:
    def deliver(self, target: CodexTarget, prompt: str) -> CodexDelivery:
        return CodexDelivery(status="retryable", detail="temporary transport failure")


def test_retryable_delivery_failure_stops_after_bounded_attempts(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-retry")
    outbox = NotificationOutbox(store)
    event = outbox.publish(
        kind="needs_codex",
        summary="review required",
        report_path=store.dir / "report.md",
        dedupe_key="terminal",
    )
    outbox.bind_codex_thread("019ff4e0-e999-7801-8eb1-543ff668b486")

    first = deliver_next(outbox, UnavailableCodex(), max_attempts=2)
    second = deliver_next(outbox, UnavailableCodex(), max_attempts=2)

    assert first.status == "retryable"
    assert second.status == "failed"
    assert first.event_id == second.event_id == event.event_id
    assert outbox.pending_events() == []


def test_terminal_observer_publishes_completed_but_ignores_manual_stop(tmp_path: Path) -> None:
    completed = SessionStore.create(tmp_path, title_hint="bridge-completed")
    now = time.time()
    completed_meta = SessionMeta(
        session_id=completed.session_id,
        status="completed",
        created_at=now,
        updated_at=now,
    )
    completed.save_meta(completed_meta)

    event = publish_terminal_event(NotificationOutbox(completed))

    assert event is not None
    assert event.kind == "completed"
    assert event.report_path == str((completed.dir / "report.md").resolve())

    stopped = SessionStore.create(tmp_path, title_hint="bridge-manual-stop")
    stopped_meta = SessionMeta(
        session_id=stopped.session_id,
        status="stopped",
        created_at=now,
        updated_at=now,
        stopped_reason="daemon_stop",
    )
    stopped.save_meta(stopped_meta)

    assert publish_terminal_event(NotificationOutbox(stopped)) is None


def _fake_codex(tmp_path: Path, mode: str) -> list[str]:
    script = tmp_path / "fake_codex.py"
    script.write_text(
        textwrap.dedent(
            """
            import json
            import sys

            mode = sys.argv[1]
            sys.stdin.read()
            if mode == "busy":
                print("thread already has an active writer")
                raise SystemExit(1)
            print(json.dumps({"type": "thread.started", "thread_id": "thread-from-fake"}))
            print(json.dumps({"type": "turn.started"}))
            print(json.dumps({"type": "turn.completed", "usage": {}}))
            """
        ),
        encoding="utf-8",
    )
    return [sys.executable, str(script), mode]


def test_codex_exec_adapter_defers_when_thread_has_an_active_writer(tmp_path: Path) -> None:
    codex = CodexExec(command=_fake_codex(tmp_path, "busy"))
    target = CodexTarget("019ff4e0-e999-7801-8eb1-543ff668b486")

    result = codex.deliver(target, "bounded notification")

    assert result.status == "busy"
    assert "active writer" in result.detail


def test_codex_exec_adapter_waits_for_turn_completion(tmp_path: Path) -> None:
    codex = CodexExec(command=_fake_codex(tmp_path, "success"))
    target = CodexTarget("019ff4e0-e999-7801-8eb1-543ff668b486")

    result = codex.deliver(target, "bounded notification")

    assert result.status == "delivered"


def test_bridge_once_observes_terminal_session_and_delivers(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-once")
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="completed",
            created_at=now,
            updated_at=now,
        )
    )
    codex = SuccessfulCodex()

    result = run_bridge_once(
        store,
        thread_id="019ff4e0-e999-7801-8eb1-543ff668b486",
        codex=codex,
    )

    assert result.status == "delivered"
    assert NotificationOutbox(store).pending_events() == []


def test_bridge_module_cli_runs_one_exact_session(tmp_path: Path, capsys: object) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-cli")
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="completed",
            created_at=now,
            updated_at=now,
        )
    )

    rc = bridge_main(
        [
            "--root",
            str(tmp_path),
            "--session",
            store.session_id,
            "--thread",
            "019ff4e0-e999-7801-8eb1-543ff668b486",
            "--once",
        ],
        codex=SuccessfulCodex(),
    )

    assert rc == 0
    output = capsys.readouterr().out  # type: ignore[attr-defined]
    assert '"status": "delivered"' in output


def test_only_one_bridge_process_can_own_a_session(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-lease")
    first = NotificationOutbox(store)
    second = NotificationOutbox(store)

    with (
        first.bridge_lease(),
        pytest.raises(RuntimeError, match="already active"),
        second.bridge_lease(),
    ):
        pass
