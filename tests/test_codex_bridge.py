import json
import sys
import textwrap
import time
from pathlib import Path

import pytest
from patrol.codex_bridge import (
    CodexAppServer,
    CodexConnection,
    CodexDelivery,
    CodexExec,
    CodexReply,
    CodexTarget,
    NotificationOutbox,
    _codex_command,
    ask_codex,
    bind_current_codex,
    bridge_manager_lease,
    publish_terminal_event,
    run_bridge_manager_once,
)
from patrol.codex_bridge import (
    main as bridge_main,
)
from patrol.runtime import run_session_tick
from patrol.session import Plan, SessionMeta, SessionStore, SkillRef
from patrol.skills.base import AgentDecision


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
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="running",
            created_at=now,
            updated_at=now,
        )
    )
    outbox = NotificationOutbox(store)
    event = outbox.publish(
        kind="needs_codex",
        summary="the task needs a human decision",
        report_path=store.dir / "report.md",
        dedupe_key="terminal",
    )
    target = outbox.bind_codex_thread("019ff4e0-e999-7801-8eb1-543ff668b486")

    result = run_bridge_manager_once(
        tmp_path,
        thread_id=target.thread_id,
        codex=BusyCodex(),
    )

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


class ContinuingCodex:
    def deliver(self, target: CodexTarget, prompt: str) -> CodexDelivery:
        return CodexDelivery(
            status="delivered",
            reply=CodexReply(text="inspect the new evidence"),
        )


class SequentialCodex:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def deliver(self, target: CodexTarget, prompt: str) -> CodexDelivery:
        self.prompts.append(prompt)
        return CodexDelivery(status="delivered", reply=CodexReply(text=self.replies.pop(0)))


def test_codex_reply_is_consumed_once_by_the_requesting_session(
    tmp_path: Path,
) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-round-trip")
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="running",
            created_at=now,
            updated_at=now,
        )
    )
    outbox = NotificationOutbox(store)
    outbox.bind_codex_thread("019ff4e0-e999-7801-8eb1-543ff668b486")
    event = outbox.publish(
        kind="needs_codex",
        summary="Patrol cannot choose the next diagnostic safely",
        report_path=store.dir / "report.md",
        dedupe_key="diagnostic-choice",
    )

    delivery = run_bridge_manager_once(
        tmp_path,
        thread_id="019ff4e0-e999-7801-8eb1-543ff668b486",
        codex=ContinuingCodex(),
    )

    assert delivery.status == "delivered"
    assert delivery.event_id == event.event_id
    assert outbox.take_reply() == CodexReply(text="inspect the new evidence")
    assert outbox.take_reply() is None


def test_one_session_has_one_pending_request_and_three_total_handoffs(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-budget")
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="running",
            created_at=now,
            updated_at=now,
        )
    )
    target = "019ff4e0-e999-7801-8eb1-543ff668b486"

    for number in range(3):
        event = ask_codex(
            store,
            summary=f"hard problem {number}",
            report_path=store.dir / "report.md",
            dedupe_key=f"problem-{number}",
            thread_id=target,
        )
        assert event is not None
        with pytest.raises(RuntimeError, match="already awaiting Codex"):
            ask_codex(
                store,
                summary="another problem",
                report_path=store.dir / "report.md",
                dedupe_key=f"other-{number}",
                thread_id=target,
            )
        assert (
            run_bridge_manager_once(
                tmp_path,
                thread_id=target,
                codex=ContinuingCodex(),
            ).status
            == "delivered"
        )
        assert NotificationOutbox(store).take_reply() is not None

    assert (
        ask_codex(
            store,
            summary="one problem too many",
            report_path=store.dir / "report.md",
            dedupe_key="problem-3",
            thread_id=target,
        )
        is None
    )


def test_one_bridge_routes_multiple_sessions_to_the_same_codex_in_order(
    tmp_path: Path,
) -> None:
    target = "019ff4e0-e999-7801-8eb1-543ff668b486"
    first = SessionStore.create(tmp_path, title_hint="bridge-first")
    second = SessionStore.create(tmp_path, title_hint="bridge-second")
    now = time.time()
    for store in (first, second):
        store.save_meta(
            SessionMeta(
                session_id=store.session_id,
                status="running",
                created_at=now,
                updated_at=now,
            )
        )
    ask_codex(
        first,
        summary="first session needs a decision",
        report_path=first.dir / "report.md",
        dedupe_key="first",
        thread_id=target,
    )
    ask_codex(
        second,
        summary="second session needs a decision",
        report_path=second.dir / "report.md",
        dedupe_key="second",
        thread_id=target,
    )
    codex = SequentialCodex(
        ["ask for the missing requirement", "continue the bounded experiment"]
    )

    assert run_bridge_manager_once(tmp_path, thread_id=target, codex=codex).status == "delivered"
    assert NotificationOutbox(first).take_reply() == CodexReply(
        text="ask for the missing requirement"
    )
    assert NotificationOutbox(second).take_reply() is None

    assert run_bridge_manager_once(tmp_path, thread_id=target, codex=codex).status == "delivered"
    assert NotificationOutbox(second).take_reply() == CodexReply(
        text="continue the bounded experiment"
    )
    assert first.session_id in codex.prompts[0]
    assert second.session_id in codex.prompts[1]


def test_connection_manager_never_delivers_another_tui_instance(tmp_path: Path) -> None:
    first_connection = CodexConnection(
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b481",
        endpoint="ws://127.0.0.1:4501",
    )
    second_connection = CodexConnection(
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b482",
        endpoint="ws://127.0.0.1:4502",
    )
    first = SessionStore.create(tmp_path, title_hint="first-tui")
    second = SessionStore.create(tmp_path, title_hint="second-tui")
    now = time.time()
    for store, connection, thread_id in (
        (first, first_connection, "019ff4e0-e999-7801-8eb1-543ff668b483"),
        (second, second_connection, "019ff4e0-e999-7801-8eb1-543ff668b484"),
    ):
        store.save_meta(
            SessionMeta(
                session_id=store.session_id,
                status="running",
                created_at=now,
                updated_at=now,
            )
        )
        outbox = NotificationOutbox(store)
        outbox.bind_codex_thread(thread_id, connection=connection)
        outbox.publish(
            kind="needs_codex",
            summary=f"{store.session_id} needs a decision",
            report_path=store.dir / "report.md",
            dedupe_key="isolation",
        )

    codex = ContinuingCodex()
    result = run_bridge_manager_once(
        tmp_path,
        connection=first_connection,
        codex=codex,
    )

    assert result.session_id == first.session_id
    assert NotificationOutbox(first).take_reply() is not None
    assert NotificationOutbox(second).take_reply() is None
    assert len(NotificationOutbox(second).pending_events()) == 1


def test_patrol_tick_requests_codex_then_executes_continue_reply_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = "019ff4e0-e999-7801-8eb1-543ff668b486"
    store = SessionStore.create(tmp_path, title_hint="bridge-patrol-loop")
    store.save_plan(
        Plan(
            goal="exercise the Codex handoff",
            success_criteria="the continued action runs once",
            skills=[SkillRef(name="handoff-fixture", config={})],
        )
    )
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="running",
            created_at=now,
            updated_at=now,
        )
    )
    continued = store.dir / "continued.txt"

    class HandoffSkill:
        def on_tick(self, live_store: SessionStore, ref: SkillRef) -> list[dict[str, str]]:
            del ref
            reply = NotificationOutbox(live_store).take_reply()
            if reply is None:
                event = ask_codex(
                    live_store,
                    summary="fixture needs Codex to choose the next action",
                    report_path=live_store.dir / "report.md",
                    dedupe_key="fixture-question",
                    thread_id=target,
                )
                return [{"action": "awaiting_codex", "event_id": event.event_id}]
            continued.write_text(reply.text, encoding="utf-8")
            return [{"action": "continued", "message": reply.text}]

        def agent_decision(
            self,
            live_store: SessionStore,
            ref: SkillRef,
            actions: list[dict[str, str]],
        ) -> AgentDecision:
            del live_store, ref, actions
            return AgentDecision(invoke=False, reason="fixture owns the handoff")

        def triggers(self, live_store: SessionStore, ref: SkillRef) -> list[object]:
            del live_store, ref
            return []

        def briefing(self, live_store: SessionStore, ref: SkillRef) -> str:
            del live_store, ref
            return "handoff fixture"

        def tools(self) -> list[object]:
            return []

    import patrol.runtime as runtime

    monkeypatch.setattr(runtime, "get_skill", lambda name: HandoffSkill())

    first_tick = run_session_tick(store, invoke_pi=False)
    assert first_tick["actions"][0]["action"] == "awaiting_codex"
    assert not continued.exists()

    assert (
        run_bridge_manager_once(
            tmp_path,
            thread_id=target,
            codex=ContinuingCodex(),
        ).status
        == "delivered"
    )

    second_tick = run_session_tick(store, invoke_pi=False)
    assert second_tick["actions"][0] == {
        "action": "continued",
        "message": "inspect the new evidence",
    }
    assert continued.read_text(encoding="utf-8") == "inspect the new evidence"
    assert NotificationOutbox(store).take_reply() is None


def test_completed_delivery_records_receipt_and_removes_pending_event(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-delivered")
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="running",
            created_at=now,
            updated_at=now,
        )
    )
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

    result = run_bridge_manager_once(
        tmp_path,
        thread_id="019ff4e0-e999-7801-8eb1-543ff668b486",
        codex=codex,
    )

    assert result.status == "delivered"
    assert outbox.pending_events() == []
    assert event.event_id in codex.prompt
    assert str(report.resolve()) in codex.prompt
    assert "Do not merely acknowledge the event" in codex.prompt
    assert "khazad-autonomous-task Skill instructions" in codex.prompt
    assert "do not provide tool-call syntax" in codex.prompt
    assert "one practical, feasible next-step recommendation" in codex.prompt


def test_durable_reply_prevents_duplicate_codex_turn_if_receipt_is_lost(
    tmp_path: Path,
) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-reply-before-receipt")
    outbox = NotificationOutbox(store)
    event = outbox.publish(
        kind="needs_codex",
        summary="review the bounded failure",
        report_path=store.dir / "report.md",
        dedupe_key="reply-before-receipt",
    )
    outbox.record_delivery(
        event,
        CodexDelivery(
            status="delivered",
            reply=CodexReply(text="try the bounded fallback"),
        ),
        max_attempts=3,
    )
    (outbox.delivery_dir / f"{event.event_id}.json").unlink()

    assert outbox.pending_events() == []
    assert outbox.take_reply() == CodexReply(text="try the bounded fallback")


class UnavailableCodex:
    def deliver(self, target: CodexTarget, prompt: str) -> CodexDelivery:
        return CodexDelivery(status="retryable", detail="temporary transport failure")


def test_retryable_delivery_failure_stops_after_bounded_attempts(tmp_path: Path) -> None:
    store = SessionStore.create(tmp_path, title_hint="bridge-retry")
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="running",
            created_at=now,
            updated_at=now,
        )
    )
    outbox = NotificationOutbox(store)
    event = outbox.publish(
        kind="needs_codex",
        summary="review required",
        report_path=store.dir / "report.md",
        dedupe_key="terminal",
    )
    outbox.bind_codex_thread("019ff4e0-e999-7801-8eb1-543ff668b486")

    first = run_bridge_manager_once(
        tmp_path,
        thread_id="019ff4e0-e999-7801-8eb1-543ff668b486",
        codex=UnavailableCodex(),
        max_attempts=2,
    )
    second = run_bridge_manager_once(
        tmp_path,
        thread_id="019ff4e0-e999-7801-8eb1-543ff668b486",
        codex=UnavailableCodex(),
        max_attempts=2,
    )

    assert first.status == "retryable"
    assert second.status == "failed"
    assert first.event_id == second.event_id == event.event_id
    assert outbox.pending_events() == []
    assert outbox.take_reply() is None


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
    assert not (completed.dir / "report.md").exists()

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
            from pathlib import Path
            import sys

            mode = sys.argv[1]
            sys.stdin.read()
            if mode == "busy":
                print("thread already has an active writer")
                raise SystemExit(1)
            if "read-only" in sys.argv:
                print("bridge unexpectedly forced a read-only sandbox")
                raise SystemExit(2)
            if "--output-last-message" in sys.argv:
                output = Path(sys.argv[sys.argv.index("--output-last-message") + 1])
                decision = json.dumps({"action": "continue", "message": "run the bounded next step"})
                if mode == "trailing-text":
                    decision += chr(10) + "I have included the bounded recommendation above."
                elif mode == "wrapped-text":
                    decision = "Here is the decision:" + chr(10) + "```json" + chr(10) + decision + chr(10) + "```"
                elif mode == "plain-text":
                    decision = (
                        "Recommendation: inspect the bounded evidence."
                        + chr(10)
                        + "Why: the terminal observation is already available."
                    )
                output.write_text(decision, encoding="utf-8")
            print(json.dumps({"type": "thread.started", "thread_id": "thread-from-fake"}))
            if mode == "model-mismatch":
                print(json.dumps({
                    "type": "item.completed",
                    "item": {
                        "type": "error",
                        "message": (
                            "This session was recorded with model `gpt-5.6-luna` but is resuming "
                            "with `gpt-5.6-sol`."
                        ),
                    },
                }))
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
    assert result.reply == CodexReply(text='{"action": "continue", "message": "run the bounded next step"}')


@pytest.mark.parametrize("mode", ["trailing-text", "wrapped-text", "plain-text"])
def test_codex_exec_adapter_transports_the_complete_last_message(
    tmp_path: Path, mode: str
) -> None:
    codex = CodexExec(command=_fake_codex(tmp_path, mode))
    target = CodexTarget("019ff4e0-e999-7801-8eb1-543ff668b486")

    result = codex.deliver(target, "bounded notification")

    assert result.status == "delivered"
    assert result.reply is not None
    assert result.reply.text.strip()


def test_codex_exec_adapter_rejects_a_model_mismatch(tmp_path: Path) -> None:
    codex = CodexExec(command=_fake_codex(tmp_path, "model-mismatch"))
    target = CodexTarget("019ff4e0-e999-7801-8eb1-543ff668b486")

    result = codex.deliver(target, "bounded notification")

    assert result.status == "permanent"
    assert "recorded with model" in result.detail


def test_app_server_adapter_requires_the_exact_connection(tmp_path: Path) -> None:
    helper = tmp_path / "helper.py"
    helper.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'status': 'delivered', 'reply': "
        "'continue safely'}))\n",
        encoding="utf-8",
    )
    connection = CodexConnection(
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b485",
        endpoint="ws://127.0.0.1:4510",
    )
    codex = CodexAppServer(connection, command=[sys.executable, str(helper)])
    matching = CodexTarget(
        "019ff4e0-e999-7801-8eb1-543ff668b486",
        connection_id=connection.connection_id,
        endpoint=connection.endpoint,
    )
    wrong = CodexTarget(
        matching.thread_id,
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b487",
        endpoint=connection.endpoint,
    )

    assert codex.deliver(matching, "bounded notification").reply == CodexReply(
        text="continue safely"
    )
    assert codex.deliver(wrong, "bounded notification").status == "permanent"


def test_ask_codex_freezes_current_tui_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SessionStore.create(tmp_path, title_hint="connected-tui")
    connection = CodexConnection(
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b488",
        endpoint="ws://127.0.0.1:4511",
    )
    connection_path = tmp_path / "connection.json"
    connection_path.write_text(json.dumps(connection.to_dict()), encoding="utf-8")
    monkeypatch.setenv("PATROL_CODEX_CONNECTION", str(connection_path))
    monkeypatch.setenv("CODEX_THREAD_ID", "019ff4e0-e999-7801-8eb1-543ff668b489")

    ask_codex(
        store,
        summary="need a bounded decision",
        report_path=store.dir / "report.md",
        dedupe_key="connected",
    )

    assert NotificationOutbox(store).codex_target() == CodexTarget(
        "019ff4e0-e999-7801-8eb1-543ff668b489",
        connection_id=connection.connection_id,
        endpoint=connection.endpoint,
    )


def test_new_session_can_bind_the_current_injectable_tui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SessionStore.create(tmp_path, title_hint="bound-at-create")
    connection = CodexConnection(
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b490",
        endpoint="ws://127.0.0.1:4514",
    )
    connection_path = tmp_path / "connection.json"
    connection_path.write_text(json.dumps(connection.to_dict()), encoding="utf-8")
    monkeypatch.setenv("PATROL_CODEX_CONNECTION", str(connection_path))
    monkeypatch.setenv("CODEX_THREAD_ID", "019ff4e0-e999-7801-8eb1-543ff668b491")

    target = bind_current_codex(store)

    assert target == CodexTarget(
        "019ff4e0-e999-7801-8eb1-543ff668b491",
        connection_id=connection.connection_id,
        endpoint=connection.endpoint,
    )


def test_plan_start_automatically_registers_the_current_injectable_tui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = CodexConnection(
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b494",
        endpoint="ws://127.0.0.1:4516",
    )
    connection_path = tmp_path / "connection.json"
    connection_path.write_text(json.dumps(connection.to_dict()), encoding="utf-8")
    monkeypatch.setenv("PATROL_CODEX_CONNECTION", str(connection_path))
    monkeypatch.setenv("CODEX_THREAD_ID", "019ff4e0-e999-7801-8eb1-543ff668b495")
    import patrol.plan as plan_module

    monkeypatch.setattr(plan_module, "suggest_skills", lambda text: [])

    store = plan_module.plan_start(tmp_path, "register this session", skills=[])

    assert NotificationOutbox(store).codex_target().thread_id.endswith("b495")


def test_background_manager_publishes_terminal_event_for_registered_session(
    tmp_path: Path,
) -> None:
    store = SessionStore.create(tmp_path, title_hint="registered-terminal")
    now = time.time()
    store.save_meta(
        SessionMeta(
            session_id=store.session_id,
            status="completed",
            created_at=now,
            updated_at=now,
        )
    )
    connection = CodexConnection(
        connection_id="019ff4e0-e999-7801-8eb1-543ff668b492",
        endpoint="ws://127.0.0.1:4515",
    )
    NotificationOutbox(store).bind_codex_thread(
        "019ff4e0-e999-7801-8eb1-543ff668b493",
        connection=connection,
    )
    connection_path = tmp_path / "terminal-connection.json"
    connection_path.write_text(json.dumps(connection.to_dict()), encoding="utf-8")

    assert (
        bridge_main(
            [
                "--root",
                str(tmp_path),
                "--connection",
                str(connection_path),
                "--once",
            ],
            codex=ContinuingCodex(),
        )
        == 0
    )
    assert NotificationOutbox(store).pending_events() == []


def test_codex_command_applies_the_explicit_local_profile_and_model() -> None:
    assert _codex_command(
        "codex",
        profile="local-reverse",
        model="gpt-5.6-luna",
        reasoning_effort="xhigh",
    ) == [
        "codex",
        "--profile",
        "local-reverse",
        "--model",
        "gpt-5.6-luna",
        "-c",
        'model_reasoning_effort="xhigh"',
    ]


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


def test_bridge_cli_without_session_routes_multiple_registered_sessions(
    tmp_path: Path, capsys: object
) -> None:
    target = "019ff4e0-e999-7801-8eb1-543ff668b486"
    first = SessionStore.create(tmp_path, title_hint="bridge-cli-first")
    second = SessionStore.create(tmp_path, title_hint="bridge-cli-second")
    now = time.time()
    for store in (first, second):
        store.save_meta(
            SessionMeta(
                session_id=store.session_id,
                status="running",
                created_at=now,
                updated_at=now,
            )
        )
    ask_codex(
        first,
        summary="first CLI request",
        report_path=first.dir / "report.md",
        dedupe_key="first-cli",
        thread_id=target,
    )
    ask_codex(
        second,
        summary="second CLI request",
        report_path=second.dir / "report.md",
        dedupe_key="second-cli",
        thread_id=target,
    )
    codex = SequentialCodex(["continue first", "ask about second"])

    for expected_session in (first.session_id, second.session_id):
        assert (
            bridge_main(
                ["--root", str(tmp_path), "--thread", target, "--once"],
                codex=codex,
            )
            == 0
        )
        output = capsys.readouterr().out  # type: ignore[attr-defined]
        assert expected_session in output
        assert '"status": "delivered"' in output


def test_only_one_bridge_manager_can_own_a_codex_thread(tmp_path: Path) -> None:
    thread_id = "019ff4e0-e999-7801-8eb1-543ff668b486"

    with (
        bridge_manager_lease(tmp_path, thread_id),
        pytest.raises(RuntimeError, match="already active"),
        bridge_manager_lease(tmp_path, thread_id),
    ):
        pass
