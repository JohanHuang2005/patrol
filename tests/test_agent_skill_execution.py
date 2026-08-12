"""Ticket 01: trusted Skill-local Agent execution through the existing Session flow."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from patrol.plan import plan_approve, plan_start
from patrol.report_final import generate_report
from patrol.runtime import resume_session_daemon, run_session_tick, stop_session_daemon
from patrol.skills import configure_skill_paths
from patrol.skills.discovery import set_extra_skill_roots


@pytest.fixture(autouse=True)
def clean_skill_registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATROL_LLM_PROVIDER", "test-provider")
    monkeypatch.setenv("PATROL_LLM_MODEL", "test-model")
    monkeypatch.setenv("PATROL_LLM_THINKING", "high")
    configure_skill_paths([])
    yield
    configure_skill_paths([])


def _write_skill(
    root: Path,
    *,
    package: str = "trusted_agent",
    name: str = "trusted-agent",
    decision: bool = True,
    decision_expression: str | None = None,
    complete_on_tick: bool = False,
    extension: bool = True,
) -> Path:
    source = root / package
    source.mkdir(parents=True)
    complete = (
        """
        meta = store.load_meta()
        meta.status = "completed"
        store.save_meta(meta)
"""
        if complete_on_tick
        else ""
    )
    (source / "skill.py").write_text(
        f"""
from patrol.session import SessionStore, SkillRef
from patrol.skills.base import AgentDecision, SkillInfo, ToolSpec

class TrustedAgentSkill:
    def describe(self):
        return SkillInfo(
            name={name!r}, title="Trusted", description="fixture",
            keywords=[{name!r}], capabilities=[], agent_enabled=True,
        )

    def draft_config(self, nl, ctx):
        return {{"approved_value": "v1"}}

    def validate_config(self, config):
        return [] if config.get("approved_value") == "v1" else ["approved_value must be v1"]

    def briefing(self, store, ref):
        return "compact runtime summary: no prior hidden conversation"

    def tools(self):
        return [ToolSpec(name="metadata_only", description="briefing metadata only")]

    def on_tick(self, store, ref):
{complete or "        pass"}
        return [{{"action": "observed", "value": ref.config["approved_value"]}}]

    def agent_decision(self, store, ref, actions):
        return AgentDecision(
            invoke={decision_expression or repr(decision)}, reason="fixture decision"
        )

    def triggers(self, store, ref):
        return []

    def report_section(self, store, ref):
        return "## trusted fixture\\n"
""",
        encoding="utf-8",
    )
    (source / "SKILL.md").write_text("# Trusted fixture instructions\n", encoding="utf-8")
    if extension:
        (source / "pi").mkdir()
        (source / "pi" / "index.ts").write_text(
            "export default function fixture() {}\n", encoding="utf-8"
        )
    return source


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "patrol"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "pi.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    return root


def _approved_agent(tmp_path: Path, *, decision: bool = True, complete: bool = False):
    skills_root = tmp_path / "skills"
    source = _write_skill(skills_root, decision=decision, complete_on_tick=complete)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan_approve(store)
    return store, source


def test_isolated_agent_freezes_and_uses_only_selected_resources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, source = _approved_agent(tmp_path)
    lock = store.load_agent_lock()
    assert lock is not None
    assert lock["agent"] == {
        "provider": "test-provider",
        "model": "test-model",
        "thinking": "high",
        "max_context_bytes": 32768,
    }
    assert lock["task"]["goal"] == "use trusted-agent"
    assert lock["skills"][0]["config_sha256"]
    assert lock["skills"][0]["skill_file"]["sha256"]
    assert lock["resources"][0]["instructions"]["sha256"]
    assert lock["resources"][0]["extension"]["sha256"]

    captured: dict[str, Any] = {}

    def fake_run(arguments: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.update(arguments=list(arguments), **kwargs)
        return subprocess.CompletedProcess(arguments, 0, stdout="decision complete", stderr="")

    import patrol.runtime as runtime

    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    monkeypatch.setenv("PATROL_LLM_MODEL", "changed-after-approval")
    result = run_session_tick(store, invoke_pi=True)

    command = captured["arguments"]
    assert result["pi"]["status"] == "ran"
    assert result["agent_decision"] == {"invoke": True, "reason": "fixture decision"}
    assert "--no-session" in command
    assert "--no-extensions" in command
    assert "--no-skills" in command
    assert "--no-builtin-tools" in command
    assert "--no-context-files" in command
    assert command[command.index("--provider") + 1] == "test-provider"
    assert command[command.index("--model") + 1] == "test-model"
    assert command[command.index("--thinking") + 1] == "high"
    assert command[command.index("--append-system-prompt") + 1] == str(
        (source / "SKILL.md").resolve()
    )
    assert "--skill" not in command
    assert command[command.index("--extension") + 1] == str((source / "pi/index.ts").resolve())
    assert "metadata_only" in captured["input"]
    assert "Non-executable ToolSpec metadata" in captured["input"]
    assert captured["env"]["PATROL_SESSION_ID"] == store.session_id
    assert captured["env"]["PATROL_PYTHON"] == sys.executable
    meta = store.load_meta()
    assert meta is not None and meta.agent_decisions == 1 and meta.failures == 0


def test_existing_supervision_cli_selects_reviews_and_runs_agent_skill(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root)
    root = _root(tmp_path)
    import patrol.cli as cli
    import patrol.runtime as runtime

    monkeypatch.setattr(cli, "project_root", lambda: root)
    assert (
        cli.main(
            [
                "--skill-path",
                str(skills_root),
                "supervise",
                "start",
                "--skill",
                "trusted-agent",
                "--text",
                "use trusted-agent",
            ]
        )
        == 0
    )
    drafted = json.loads(capsys.readouterr().out)
    assert "agent: test-provider/test-model thinking=high" in drafted["plan_summary"]
    assert drafted["review_required"]["budgets"]["max_agent_decisions"] > 0
    session_id = drafted["session_id"]

    assert (
        cli.main(
            [
                "--skill-path",
                str(skills_root),
                "plan",
                "approve",
                "--session",
                session_id,
            ]
        )
        == 0
    )
    capsys.readouterr()
    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda arguments, **kwargs: subprocess.CompletedProcess(
            arguments, 0, stdout="done", stderr=""
        ),
    )
    # No --skill-path here: the approved lock restores only its frozen trusted root.
    assert cli.main(["run", "tick", "--session", session_id, "--pi"]) == 0
    tick = json.loads(capsys.readouterr().out)
    assert tick["pi_status"] == "ran"


def test_skill_can_skip_pi_without_losing_next_wakeup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = _approved_agent(tmp_path, decision=False)
    import patrol.runtime as runtime

    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("Pi must not run on a skipped tick"),
    )
    result = run_session_tick(store, invoke_pi=True)

    assert result["pi"] == {"status": "skipped", "reason": "fixture decision"}
    assert result["next_wake_at"] is not None
    assert store.load_meta().agent_decisions == 0


def test_invalid_skill_config_is_a_hard_approval_error(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan = store.load_plan()
    assert plan is not None
    plan.skills[0].config["approved_value"] = "invalid"
    store.save_plan(plan)

    with pytest.raises(RuntimeError, match="approved_value must be v1"):
        plan_approve(store)

    assert store.load_meta().status == "drafting"
    assert store.load_agent_lock() is None


def test_approval_writes_status_and_agent_lock_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])

    monkeypatch.setattr(
        store,
        "_write_session_doc",
        lambda doc: (_ for _ in ()).throw(OSError("write failed")),
    )
    with pytest.raises(OSError, match="write failed"):
        plan_approve(store)

    assert store.load_meta().status == "drafting"
    assert store.load_agent_lock() is None


def test_changed_resource_stops_before_skill_or_pi_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, source = _approved_agent(tmp_path)
    (source / "SKILL.md").write_text("# changed\n", encoding="utf-8")
    import patrol.runtime as runtime

    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("Pi must not run after integrity failure"),
    )
    result = run_session_tick(store, invoke_pi=True)

    assert result["status"] == "stopped"
    assert result["wakeups"] == 0
    assert "approved resource changed" in store.load_meta().stopped_reason


def test_changed_skill_package_helper_stops_before_import(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    source = _write_skill(skills_root)
    (source / "__init__.py").write_text("VALUE = 'approved'\n", encoding="utf-8")
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan_approve(store)
    (source / "__init__.py").write_text("VALUE = 'changed'\n", encoding="utf-8")

    result = run_session_tick(store, invoke_pi=True)

    assert result["status"] == "stopped"
    assert "__init__.py" in store.load_meta().stopped_reason


def test_agent_instructions_share_the_frozen_context_bound(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    source = _write_skill(skills_root)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan = store.load_plan()
    assert plan is not None
    plan.agent.max_context_bytes = 4096
    store.save_plan(plan)
    (source / "SKILL.md").write_text("x" * 2500, encoding="utf-8")

    with pytest.raises(RuntimeError, match="leave no bounded briefing context"):
        plan_approve(store)

    assert store.load_meta().status == "drafting"


def test_changed_approved_task_stops_before_agent_context_is_built(tmp_path: Path) -> None:
    store, _ = _approved_agent(tmp_path)
    plan = store.load_plan()
    assert plan is not None
    plan.goal = "changed after approval"
    plan.intent = None
    store.save_plan(plan)

    result = run_session_tick(store, invoke_pi=True)

    assert result["status"] == "stopped"
    assert "approved task changed" in store.load_meta().stopped_reason


def test_cli_open_records_integrity_failure_before_loading_skill_code(tmp_path: Path) -> None:
    store, source = _approved_agent(tmp_path)
    (source / "skill.py").write_text("# changed\n", encoding="utf-8")
    from patrol.cli import _open_session

    with pytest.raises(RuntimeError, match="Agent Skill integrity failure"):
        _open_session(store.root, store.session_id)

    assert store.load_meta().status == "stopped"
    assert "approved resource changed" in store.load_meta().stopped_reason


def test_agent_resources_require_a_configured_trusted_root(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    # Keep the already loaded Skill but remove its source from configured trust roots.
    set_extra_skill_roots([])

    with pytest.raises(RuntimeError, match="outside configured trusted roots"):
        plan_approve(store)


def test_more_than_one_tool_owning_skill_is_rejected(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root, package="first", name="first-agent")
    _write_skill(skills_root, package="second", name="second-agent")
    configure_skill_paths([skills_root])
    store = plan_start(
        _root(tmp_path),
        "use two agents",
        skills=["first-agent", "second-agent"],
    )

    with pytest.raises(RuntimeError, match="at most one selected Skill"):
        plan_approve(store)


def test_budgets_and_completion_are_checked_before_more_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completed, _ = _approved_agent(tmp_path / "completed", complete=True)
    import patrol.runtime as runtime

    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("completed tick must suppress Pi"),
    )
    result = run_session_tick(completed, invoke_pi=True)
    assert result["status"] == "completed"
    assert result["pi"]["reason"] == "session_completed"

    limited, _ = _approved_agent(tmp_path / "limited")
    meta = limited.load_meta()
    plan = limited.load_plan()
    assert meta is not None and plan is not None
    meta.wakeups = plan.budgets.max_wakeups
    limited.save_meta(meta)
    result = run_session_tick(limited, invoke_pi=True)
    assert result["status"] == "stopped"
    assert result["wakeups"] == plan.budgets.max_wakeups
    assert result["actions"] == []


def test_consecutive_pi_failures_back_off_and_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan = store.load_plan()
    assert plan is not None
    plan.budgets.max_failures = 2
    store.save_plan(plan)
    plan_approve(store)

    import patrol.runtime as runtime

    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda arguments, **kwargs: subprocess.CompletedProcess(
            arguments, 7, stdout="", stderr="provider down"
        ),
    )
    first = run_session_tick(store, invoke_pi=True)
    assert first["status"] == "running"
    assert first["interval_sec"] == 7200
    assert store.load_meta().failures == 1

    second = run_session_tick(store, invoke_pi=True)
    assert second["status"] == "stopped"
    assert store.load_meta().failures == 2
    assert store.load_meta().stopped_reason.startswith("max_failures")


def test_skipped_tick_does_not_erase_consecutive_provider_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(
        skills_root,
        decision_expression="store.load_meta().wakeups != 2",
    )
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan = store.load_plan()
    assert plan is not None
    plan.budgets.max_failures = 2
    store.save_plan(plan)
    plan_approve(store)

    import patrol.runtime as runtime

    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda arguments, **kwargs: subprocess.CompletedProcess(
            arguments, 7, stdout="", stderr="provider down"
        ),
    )
    assert run_session_tick(store, invoke_pi=True)["status"] == "running"
    skipped = run_session_tick(store, invoke_pi=True)
    assert skipped["pi"]["status"] == "skipped"
    assert store.load_meta().failures == 1
    assert run_session_tick(store, invoke_pi=True)["status"] == "stopped"


def test_structured_pi_tool_failure_counts_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan = store.load_plan()
    assert plan is not None
    plan.budgets.max_failures = 1
    store.save_plan(plan)
    plan_approve(store)

    import patrol.runtime as runtime

    event = json.dumps(
        {
            "type": "tool_execution_end",
            "toolName": "fixture_tool",
            "result": {"error": "remote unavailable"},
            "isError": True,
        }
    )
    monkeypatch.setattr(
        runtime.subprocess,
        "run",
        lambda arguments, **kwargs: subprocess.CompletedProcess(
            arguments, 0, stdout=event, stderr=""
        ),
    )

    result = run_session_tick(store, invoke_pi=True)

    assert result["pi"]["status"] == "tool_failed"
    assert result["status"] == "stopped"
    assert store.load_meta().failures == 1


def test_published_manual_stop_during_failed_pi_keeps_manual_stop_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skills_root = tmp_path / "skills"
    _write_skill(skills_root)
    configure_skill_paths([skills_root])
    store = plan_start(_root(tmp_path), "use trusted-agent", skills=["trusted-agent"])
    plan = store.load_plan()
    assert plan is not None
    plan.budgets.max_failures = 1
    store.save_plan(plan)
    plan_approve(store)

    import patrol.runtime as runtime

    def fail_after_stop(selected: Any, briefing: str) -> dict[str, Any]:
        del briefing
        # stop publishes this flag before waiting for the action lock. This is
        # the narrow interleaving where failure accounting used to win.
        (selected.dir / "STOP").write_text("1", encoding="utf-8")
        return {"status": "tool_failed", "error": "tool rejected after stop"}

    monkeypatch.setattr(runtime, "_maybe_run_pi", fail_after_stop)
    result = run_session_tick(store, invoke_pi=True)

    meta = store.load_meta()
    assert meta is not None
    assert result["status"] == "stopped"
    assert result["pi"]["status"] == "tool_failed"
    assert meta.stopped_reason == "daemon_stop"
    assert meta.failures == 0


def test_existing_report_stop_and_resume_surfaces_work_for_external_agent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = _approved_agent(tmp_path)
    meta = store.load_meta()
    assert meta is not None
    meta.status = "running"
    store.save_meta(meta)
    assert Path(generate_report(store)["report_md"]).is_file()
    stop_session_daemon(store)
    assert store.load_meta().status == "stopped"

    calls: list[dict[str, Any]] = []
    import patrol.runtime as runtime

    monkeypatch.setattr(
        runtime,
        "validate_daemon_environment",
        lambda store, *, invoke_pi: None,
    )
    monkeypatch.setattr(
        runtime.subprocess,
        "Popen",
        lambda arguments, **kwargs: calls.append({"arguments": arguments, **kwargs}) or object(),
    )
    resumed = resume_session_daemon(store, foreground=False)
    assert resumed["status"] == "resumed"
    assert calls[0]["start_new_session"] is True


def test_background_resume_rejects_missing_explicit_node_before_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = _approved_agent(tmp_path)
    calls: list[list[str]] = []
    import patrol.runtime as runtime

    monkeypatch.setenv("PATROL_NODE_BIN", str(tmp_path / "missing-node"))
    monkeypatch.setattr(
        runtime.subprocess,
        "Popen",
        lambda arguments, **kwargs: calls.append(arguments) or object(),
    )

    with pytest.raises(RuntimeError, match="PATROL_NODE_BIN"):
        resume_session_daemon(store, foreground=False)

    assert calls == []
    assert store.load_meta().status == "approved"


def test_background_resume_rejects_non_node_executable_before_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = _approved_agent(tmp_path)
    import patrol.runtime as runtime

    monkeypatch.setenv("PATROL_NODE_BIN", "/bin/true")

    with pytest.raises(RuntimeError, match="working Node.js"):
        runtime.validate_daemon_environment(store, invoke_pi=True)

    assert store.load_meta().status == "approved"
