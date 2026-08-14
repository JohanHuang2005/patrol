"""Session runtime — wake by schedule, run skill on_tick, build briefing, optional Pi."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from patrol.agent_resources import (
    AgentIntegrityError,
    activate_and_verify_agent_lock,
    agent_briefing_limit,
    frozen_agent_settings,
    frozen_task,
    isolated_pi_resource_args,
    verify_agent_lock,
)
from patrol.changes import record_change
from patrol.codex_handoff import constrain_next_wake
from patrol.env import env_get
from patrol.guardrails import get_project_boundary
from patrol.schedule import apply_triggers, ensure_schedule, sleep_remaining
from patrol.session import SessionStore, session_action_lock
from patrol.skills import get_skill
from patrol.skills.base import AgentDecision
from patrol.timefmt import format_cst
from patrol.transcript import append_event, archive_text


def _roll_think_dir(think_dir: Path, *, keep: int = 5) -> None:
    if not think_dir.is_dir():
        return
    files = sorted(
        think_dir.glob("patrol_briefing_*.md"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for old in files[keep:]:
        with suppress(OSError):
            old.unlink()


def _bounded_text(value: str, limit: int) -> str:
    raw = value.encode("utf-8")
    if len(raw) <= limit:
        return value
    suffix = b"\n... [briefing truncated]\n"
    return (raw[: max(0, limit - len(suffix))] + suffix).decode("utf-8", errors="ignore")


def build_briefing(
    store: SessionStore,
    *,
    observations: list[dict[str, Any]] | None = None,
) -> str:
    plan = store.load_plan()
    meta = store.load_meta()
    sch = store.load_schedule()
    lock = store.load_agent_lock()
    task = frozen_task(lock) if lock is not None else None
    lines = [
        f"# Patrol briefing — session `{store.session_id}`",
        "",
        f"- status: `{meta.status if meta else '?'}`",
        f"- generated_at: `{format_cst()}`",
        f"- next_wake_at: `{format_cst(sch.next_wake_at) if sch.next_wake_at else '-'}`",
        f"- current_interval_sec: `{sch.current_interval_sec or sch.initial_interval_sec}`",
        "",
        "## Goal",
        (str(task["goal"]) if task is not None else (plan.goal if plan else "")),
        "",
        "## Success criteria",
        (
            str(task["success_criteria"])
            if task is not None
            else (plan.success_criteria if plan else "")
        ),
        "",
        "## Mounted skills",
    ]
    if plan:
        for ref in plan.skills:
            skill = get_skill(ref.name)
            lines.append(skill.briefing(store, ref))
            lines.append("")
    tools = []
    if plan:
        for ref in plan.skills:
            for t in get_skill(ref.name).tools():
                tools.append(f"- `{t.name}`: {t.description}")
    if tools:
        lines += ["## Non-executable ToolSpec metadata", *tools, ""]
    if observations is not None:
        lines += [
            "## Current bounded observations",
            json.dumps(observations, ensure_ascii=False, sort_keys=True)[:12_000],
            "",
        ]
    if plan and meta:
        lines += [
            "## Remaining generic budget",
            f"- wakeups: {max(0, plan.budgets.max_wakeups - meta.wakeups)}",
            f"- agent_decisions: {max(0, plan.budgets.max_agent_decisions - meta.agent_decisions)}",
            "- consecutive_failures_before_stop: "
            f"{max(0, plan.budgets.max_failures - meta.failures)}",
            "",
        ]
    lines += [
        "## Rules",
        "- Stay within the approved plan and skill configs.",
        "- Record meaningful actions; prefer config/scripted ops over ad-hoc destructive changes.",
        "- If schedule should change, explain why (runtime will also auto-adjust from triggers).",
    ]
    briefing = "\n".join(lines) + "\n"
    limit = (
        agent_briefing_limit(lock)
        if lock is not None
        else (plan.agent.max_context_bytes if plan else 32_768)
    )
    return _bounded_text(briefing, int(limit))


def summarize_tick_result(result: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
    from patrol.tool_summary import summarize_tick

    return summarize_tick(result, full=full)


def run_session_tick(store: SessionStore, *, invoke_pi: bool = False) -> dict[str, Any]:
    agent_lock = store.load_agent_lock()
    plan = store.load_plan()
    meta = store.load_meta()
    if plan is None or meta is None:
        raise RuntimeError("session missing plan/meta")
    if meta.status not in ("approved", "running"):
        raise RuntimeError(f"session status={meta.status}; approve/start first")

    stop_reason = _pre_tick_stop_reason(plan, meta)
    if stop_reason:
        return _stopped_tick(store, meta, reason=stop_reason)

    if agent_lock is not None:
        try:
            activate_and_verify_agent_lock(plan, agent_lock)
        except (AgentIntegrityError, KeyError, OSError, ValueError) as error:
            return _stopped_tick(store, meta, reason=f"skill_integrity: {str(error)[:500]}")

    meta.status = "running"
    meta.wakeups += 1
    store.save_meta(meta)
    ensure_schedule(store)

    all_actions: list[dict[str, Any]] = []
    all_triggers = []
    action_by_skill: dict[str, list[dict[str, Any]]] = {}
    skill_failure: str | None = None
    for ref in plan.skills:
        skill = get_skill(ref.name)
        latest = store.load_plan()
        live_ref = next((s for s in (latest.skills if latest else []) if s.name == ref.name), ref)
        try:
            actions = skill.on_tick(store, live_ref)
        except Exception as error:  # noqa: BLE001 - plugin failures are bounded runtime evidence
            skill_failure = f"{ref.name}.on_tick: {type(error).__name__}: {str(error)[:400]}"
            actions = [{"action": "skill_error", "skill": ref.name, "error": skill_failure}]
        action_by_skill[ref.name] = actions
        all_actions.extend(actions)
        # reload again — on_tick may persist config updates (e.g. download last_status)
        latest2 = store.load_plan()
        live_ref2 = next(
            (s for s in (latest2.skills if latest2 else []) if s.name == ref.name), live_ref
        )
        if skill_failure is None:
            try:
                all_triggers.extend(skill.triggers(store, live_ref2))
            except Exception as error:  # noqa: BLE001
                skill_failure = f"{ref.name}.triggers: {type(error).__name__}: {str(error)[:400]}"
                all_actions.append(
                    {"action": "skill_error", "skill": ref.name, "error": skill_failure}
                )

    # A skill may finish or stop its own workflow during on_tick.
    meta = store.load_meta() or meta

    explicit_decisions: list[AgentDecision] = []
    if skill_failure is None and meta.status not in ("stopped", "completed"):
        for ref in plan.skills:
            skill = get_skill(ref.name)
            decide = getattr(skill, "agent_decision", None)
            if not callable(decide):
                continue
            try:
                raw_decision = decide(store, ref, action_by_skill.get(ref.name, []))
                if isinstance(raw_decision, AgentDecision):
                    explicit_decisions.append(raw_decision)
                elif isinstance(raw_decision, bool):
                    explicit_decisions.append(AgentDecision(invoke=raw_decision))
                else:
                    raise TypeError("agent_decision must return AgentDecision or bool")
            except Exception as error:  # noqa: BLE001
                skill_failure = (
                    f"{ref.name}.agent_decision: {type(error).__name__}: {str(error)[:400]}"
                )
                all_actions.append(
                    {"action": "skill_error", "skill": ref.name, "error": skill_failure}
                )
                break

    briefing = build_briefing(store, observations=all_actions)
    ts = time.strftime("%Y%m%d-%H%M%S")
    brief_path: Path | None = None
    if store.is_debug:
        brief_path = store.ensure_subdir("debug") / "think" / f"patrol_briefing_{ts}.md"
        brief_path.parent.mkdir(parents=True, exist_ok=True)
        brief_path.write_text(briefing, encoding="utf-8")
        _roll_think_dir(brief_path.parent, keep=int(env_get("PATROL_KEEP_THINK", "5") or "5"))
    # Always journal a compact think summary (never full briefing / full runs table)
    summary_lines = [
        line
        for line in briefing.splitlines()
        if line.startswith("- ") or line.startswith("# ") or line.startswith("## ")
    ][:40]
    append_event(
        store,
        role="system",
        content="\n".join(summary_lines)[:1500],
        event_type="briefing",
        meta={
            "path": str(brief_path) if brief_path else None,
            "bytes": len(briefing.encode("utf-8")),
            "wakeups": meta.wakeups,
        },
    )
    record_change(
        store,
        kind="tick",
        summary=(
            f"wakeup#{meta.wakeups} actions={len(all_actions)} "
            f"triggers={[t.name for t in all_triggers]}"
        ),
        payload={"actions": all_actions, "triggers": [t.__dict__ for t in all_triggers]},
    )

    decision = (
        AgentDecision(
            invoke=any(item.invoke for item in explicit_decisions),
            reason="; ".join(item.reason for item in explicit_decisions if item.reason),
        )
        if explicit_decisions
        else AgentDecision(invoke=True, reason="legacy default")
    )

    # A deterministic Skill may finish or stop the Session during on_tick.
    meta = store.load_meta() or meta
    pi_result: dict[str, Any] | None = None
    if meta.status in ("stopped", "completed"):
        pi_result = {"status": "skipped", "reason": f"session_{meta.status}"}
    elif skill_failure is not None:
        pi_result = {"status": "skipped", "reason": "skill_failure"}
    elif invoke_pi and decision.invoke:
        if meta.agent_decisions >= plan.budgets.max_agent_decisions:
            return _stopped_tick(
                store,
                meta,
                reason="max_agent_decisions",
                actions=all_actions,
                triggers=all_triggers,
                agent_decision=decision,
            )
        if agent_lock is not None:
            try:
                latest_plan = store.load_plan() or plan
                verify_agent_lock(latest_plan, agent_lock)
            except (AgentIntegrityError, KeyError, OSError, ValueError) as error:
                return _stopped_tick(
                    store,
                    meta,
                    reason=f"skill_integrity: {str(error)[:500]}",
                    actions=all_actions,
                    triggers=all_triggers,
                    agent_decision=decision,
                )
        meta.agent_decisions += 1
        store.save_meta(meta)
        pi_result = _maybe_run_pi(store, briefing)
    elif invoke_pi:
        pi_result = {"status": "skipped", "reason": decision.reason or "skill_decision"}

    # A trusted tool may conclude the Skill-owned task during the Pi process.
    meta = store.load_meta() or meta
    sch = apply_triggers(store, all_triggers)
    failed = skill_failure is not None or _pi_failed(pi_result, isolated=agent_lock is not None)
    # A manual stop or Skill-owned conclusion can linearize while Pi is running.
    # The Pi result remains visible evidence, but it must not overwrite that
    # already-terminal outcome with failure-budget state.
    if failed:
        with session_action_lock(store):
            meta = store.load_meta() or meta
            stopping = (store.dir / "STOP").exists()
            if stopping and meta.status not in ("stopped", "completed"):
                meta.status = "stopped"
                meta.stopped_reason = "daemon_stop"
                store.save_meta(meta)
            if meta.status in ("stopped", "completed") or stopping:
                pass
            else:
                meta.failures += 1
                if meta.failures >= plan.budgets.max_failures:
                    meta.status = "stopped"
                    detail = skill_failure or str(
                        (pi_result or {}).get("error") or (pi_result or {}).get("status")
                    )
                    meta.stopped_reason = f"max_failures: {detail[:500]}"
                    store.save_meta(meta)
                else:
                    store.save_meta(meta)
                    from patrol.schedule import set_interval

                    current = sch.current_interval_sec or sch.initial_interval_sec
                    sch = set_interval(
                        store,
                        min(sch.max_interval_sec, max(sch.min_interval_sec, current * 2)),
                        reason="agent_failure_backoff",
                    )
    elif agent_lock is None or (pi_result or {}).get("status") == "ran":
        with session_action_lock(store):
            meta = store.load_meta() or meta
            stopping = (store.dir / "STOP").exists()
            if stopping and meta.status not in ("stopped", "completed"):
                meta.status = "stopped"
                meta.stopped_reason = "daemon_stop"
                store.save_meta(meta)
            if meta.status not in ("stopped", "completed") and not stopping and meta.failures:
                meta.failures = 0
                store.save_meta(meta)

    meta = store.load_meta() or meta
    sch = constrain_next_wake(store, sch)
    _generate_terminal_report(store, meta)

    from patrol.token_usage import ensure_token_usage_summary

    ensure_token_usage_summary(store)

    return {
        "session_id": store.session_id,
        "wakeups": meta.wakeups,
        "actions": all_actions,
        "triggers": [t.__dict__ for t in all_triggers],
        "next_wake_at": sch.next_wake_at,
        "interval_sec": sch.current_interval_sec,
        "briefing_path": str(brief_path) if brief_path else None,
        "pi": pi_result,
        "agent_decision": {"invoke": decision.invoke, "reason": decision.reason},
        "status": meta.status,
    }


def _pre_tick_stop_reason(plan: Any, meta: Any) -> str | None:
    if meta.failures >= plan.budgets.max_failures:
        return "max_failures"
    if meta.wakeups >= plan.budgets.max_wakeups:
        return "max_wakeups"
    if meta.agent_decisions >= plan.budgets.max_agent_decisions:
        return "max_agent_decisions"
    if (
        meta.approved_at
        and (time.time() - meta.approved_at) / 3600.0 >= plan.budgets.max_wall_hours
    ):
        return "max_wall_hours"
    return None


def _stopped_tick(
    store: SessionStore,
    meta: Any,
    *,
    reason: str,
    actions: list[dict[str, Any]] | None = None,
    triggers: list[Any] | None = None,
    agent_decision: AgentDecision | None = None,
) -> dict[str, Any]:
    meta.status = "stopped"
    meta.stopped_reason = reason
    store.save_meta(meta)
    sch = store.load_schedule()
    _generate_terminal_report(store, meta)
    return {
        "session_id": store.session_id,
        "wakeups": meta.wakeups,
        "actions": actions or [],
        "triggers": [item.__dict__ for item in (triggers or [])],
        "next_wake_at": sch.next_wake_at,
        "interval_sec": sch.current_interval_sec or sch.initial_interval_sec,
        "briefing_path": None,
        "pi": {"status": "skipped", "reason": reason},
        "agent_decision": (
            {"invoke": agent_decision.invoke, "reason": agent_decision.reason}
            if agent_decision
            else None
        ),
        "status": meta.status,
    }


def _generate_terminal_report(store: SessionStore, meta: Any) -> None:
    """Patrol owns report generation; the Bridge only transports its path."""

    if meta.status not in {"stopped", "completed"}:
        return
    try:
        from patrol.report_final import generate_report

        generate_report(store)
    except Exception as error:  # noqa: BLE001 - terminal evidence must remain durable
        append_event(
            store,
            role="system",
            content=f"Final report generation failed: {type(error).__name__}: {str(error)[:500]}",
            event_type="report_error",
        )


def _pi_failed(result: dict[str, Any] | None, *, isolated: bool) -> bool:
    if result is None:
        return False
    if result.get("status") in {"timeout", "failed", "tool_failed", "integrity_failed"}:
        return True
    if result.get("status") == "ran" and int(result.get("exit_code") or 0) != 0:
        return True
    return (
        isolated
        and result.get("status") == "skipped"
        and result.get("reason") == "no scripts/pi.sh"
    )


def run_session_daemon(store: SessionStore, *, invoke_pi: bool = True) -> None:
    state_dir = store.dir
    pid_path = state_dir / "daemon.pid"
    stop_path = state_dir / "STOP"
    pid_path.write_text(str(os.getpid()), encoding="utf-8")

    def _handle_stop(signum, frame):  # noqa: ANN001, ARG001
        stop_path.write_text("1", encoding="utf-8")

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    try:
        while True:
            if stop_path.exists():
                break
            meta = store.load_meta()
            if meta and meta.status in ("stopped", "completed"):
                break
            result = run_session_tick(store, invoke_pi=invoke_pi)
            print(json.dumps({"tick": result}, ensure_ascii=False), flush=True)
            if result.get("status") in ("stopped", "completed"):
                break
            remaining = sleep_remaining(store)
            while remaining > 0:
                if stop_path.exists():
                    return
                step = min(5.0, remaining)
                time.sleep(step)
                remaining = sleep_remaining(store)
    finally:
        if pid_path.exists():
            pid_path.unlink()


def stop_session_daemon(store: SessionStore) -> str:
    stop_path = store.dir / "STOP"
    pid_path = store.dir / "daemon.pid"
    stop_path.write_text("1", encoding="utf-8")
    # A stop returns only after any already-linearized Skill mutation finishes. New
    # mutations see STOP while holding the same lock and fail closed.
    with session_action_lock(store):
        meta = store.load_meta()
        if meta and meta.status in {"approved", "running"}:
            meta.status = "stopped"
            meta.stopped_reason = "daemon_stop"
            store.save_meta(meta)
        if not pid_path.exists():
            return "no daemon.pid; STOP flag written"
        try:
            pid = int(pid_path.read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return f"stopped daemon {pid}"
                time.sleep(0.05)
            return f"sent SIGTERM to {pid}; termination pending"
        except Exception as exc:  # noqa: BLE001
            return f"STOP written; kill failed: {exc}"


def validate_daemon_environment(store: SessionStore, *, invoke_pi: bool) -> None:
    """Fail before daemon launch when its Pi runtime cannot start."""
    if not invoke_pi or not (store.root / "scripts" / "pi.sh").is_file():
        return
    configured = os.environ.get("PATROL_NODE_BIN", "").strip()
    if configured:
        node = Path(configured)
        if not node.is_absolute() or not node.is_file() or not os.access(node, os.X_OK):
            raise RuntimeError("PATROL_NODE_BIN must be an absolute executable Node.js binary")
        resolved = str(node)
    else:
        resolved = shutil.which("node") or ""
    if not resolved:
        raise RuntimeError(
            "node not found; set PATROL_NODE_BIN to an absolute executable Node.js binary"
        )
    try:
        version = subprocess.run(
            [resolved, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"Node.js preflight failed: {error}") from error
    if version.returncode != 0 or not version.stdout.strip().startswith("v"):
        raise RuntimeError(
            "Node.js preflight failed; PATROL_NODE_BIN must point to a working Node.js binary"
        )


def resume_session_daemon(
    store: SessionStore, *, invoke_pi: bool = True, foreground: bool = False
) -> dict[str, Any]:
    """Resume a stopped or interrupted supervision task daemon."""
    validate_daemon_environment(store, invoke_pi=invoke_pi)
    with session_action_lock(store):
        meta = store.load_meta()
        if meta is None:
            raise RuntimeError("session missing meta")
        if meta.status == "drafting":
            raise RuntimeError("cannot resume drafting session; approve first")
        pid_path = store.dir / "daemon.pid"
        if pid_path.exists():
            try:
                pid = int(pid_path.read_text(encoding="utf-8").strip())
                os.kill(pid, 0)
                if meta.status == "stopped":
                    raise RuntimeError(
                        f"cannot resume while stopped daemon {pid} is still terminating"
                    )
                sch = store.load_schedule()
                return {
                    "status": "already_running",
                    "pid": pid,
                    "session_id": store.session_id,
                    "next_wake_at": sch.next_wake_at,
                }
            except (ProcessLookupError, ValueError, OSError):
                pid_path.unlink(missing_ok=True)

        stop_path = store.dir / "STOP"
        stop_path.unlink(missing_ok=True)
        if meta.status == "stopped" and meta.stopped_reason in (
            None,
            "daemon_stop",
            "manual",
        ):
            meta.status = "running"
            meta.stopped_reason = None
            store.save_meta(meta)
        elif meta.status == "approved":
            meta.status = "running"
            store.save_meta(meta)

    if foreground:
        run_session_daemon(store, invoke_pi=invoke_pi)
        return {"status": "foreground_finished", "session_id": store.session_id}

    log = (
        store.ensure_subdir("debug") / "patrol.log" if store.is_debug else store.dir / "patrol.log"
    )
    if store.is_debug:
        log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "patrol.cli",
        "run",
        "start",
        "--session",
        store.session_id,
        "--foreground",
    ]
    if not invoke_pi:
        cmd.append("--no-pi")
    env = {
        **os.environ,
        "PYTHONPATH": str(store.root / "src")
        + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""),
    }
    with log.open("a", encoding="utf-8") as fh:
        subprocess.Popen(
            cmd,
            cwd=str(store.root),
            env=env,
            stdout=fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    sch = store.load_schedule()
    return {
        "status": "resumed",
        "session_id": store.session_id,
        "log": str(log),
        "next_wake_at": sch.next_wake_at,
    }


def _maybe_run_pi(store: SessionStore, briefing: str) -> dict[str, Any]:
    """Run one fresh Pi decision, isolated when an approved Agent lock exists."""
    from patrol.token_usage import ingest_patrol_sessions, snapshot_session_files

    pi_sh = store.root / "scripts" / "pi.sh"
    if not pi_sh.exists():
        return {"status": "skipped", "reason": "no scripts/pi.sh"}
    timeout = int(env_get("PATROL_PI_TIMEOUT_SEC", "600") or "600")
    agent_lock = store.load_agent_lock()
    plan = store.load_plan()
    if agent_lock is not None:
        if plan is None:
            return {"status": "integrity_failed", "error": "session plan missing"}
        agent = frozen_agent_settings(agent_lock)
        cmd = [
            "bash",
            str(pi_sh),
            "--print",
            "--mode",
            "json",
            "--no-session",
            "--no-extensions",
            "--no-skills",
            "--no-builtin-tools",
            "--no-context-files",
            "--no-prompt-templates",
            "--thinking",
            str(agent["thinking"]),
            "--provider",
            str(agent["provider"]),
            "--model",
            str(agent["model"]),
            *isolated_pi_resource_args(agent_lock),
        ]
        boundary = None
        prompt = (
            "You are making one fresh decision for an approved Patrol session. "
            "Follow only the frozen Skill instructions and use only the tools supplied "
            "by that Skill. Do not assume access to shell, generic files, global Skills, "
            "extensions, or prior conversation.\n\n" + briefing
        )
    else:
        provider = env_get("PATROL_LLM_PROVIDER") or os.environ.get("PI_PROVIDER") or ""
        model = env_get("PATROL_LLM_MODEL") or os.environ.get("PI_MODEL") or ""
        cmd = ["bash", str(pi_sh), "--print", "--mode", "text", "--thinking", "medium"]
        if provider:
            cmd += ["--provider", provider]
        if model:
            cmd += ["--model", model]
        boundary = get_project_boundary(store)
        prompt = _legacy_pi_prompt(briefing)
    patrol_env = {
        **os.environ,
        "no_proxy": os.environ.get("no_proxy", "127.0.0.1,localhost"),
        "PATROL_MODE": "1",
        "PATROL_SESSION_ID": store.session_id,
        "PATROL_ROOT": str(store.root),
        "PATROL_PYTHON": sys.executable,
    }
    if boundary is not None:
        patrol_env["PATROL_PROJECT_ROOT"] = str(boundary)
    patrol_ts = time.time()
    sessions_before = snapshot_session_files(store.root / "records" / "sessions")
    try:
        proc = subprocess.run(
            cmd,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=timeout,
            cwd=str(boundary or store.root),
            env=patrol_env,
        )
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        archive_text(store, f"patrol_result_{int(time.time())}.txt", out)
        append_event(
            store,
            role="assistant",
            content=out[:4000] + ("…" if len(out) > 4000 else ""),
            event_type="pi_patrol",
            meta={"chars": len(out), "truncated": len(out) > 4000},
        )
        token_usage = ingest_patrol_sessions(store, sessions_before, patrol_ts=patrol_ts)
        if proc.returncode != 0:
            return {
                "status": "failed",
                "exit_code": proc.returncode,
                "chars": len(out),
                "error": out[-500:] or f"Pi exited {proc.returncode}",
                "token_usage": token_usage,
            }
        tool_failures = _pi_tool_failures(out)
        if tool_failures:
            return {
                "status": "tool_failed",
                "exit_code": proc.returncode,
                "chars": len(out),
                "error": tool_failures[0],
                "tool_failures": len(tool_failures),
                "token_usage": token_usage,
            }
        return {
            "status": "ran",
            "exit_code": proc.returncode,
            "chars": len(out),
            "token_usage": token_usage,
        }
    except subprocess.TimeoutExpired:
        append_event(store, role="system", content="pi patrol timeout", event_type="pi_timeout")
        return {"status": "timeout"}
    except Exception as exc:  # noqa: BLE001
        append_event(store, role="system", content=str(exc), event_type="pi_error")
        return {"status": "failed", "error": str(exc)}


def _pi_tool_failures(output: str) -> list[str]:
    """Read Pi JSON events and return bounded executable-tool failures."""

    failures: list[str] = []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("type") != "tool_execution_end":
            continue
        if not bool(event.get("isError")):
            continue
        name = str(event.get("toolName") or "unknown_tool")
        result = event.get("result")
        failures.append(f"{name}: {str(result)[:400]}")
    return failures[:20]


def _legacy_pi_prompt(briefing: str) -> str:
    return (
        "You are on patrol for an approved session. Follow the briefing.\n"
        "Use patrol tools only (`patrol_enqueue`, `patrol_update_hardware`, "
        "`patrol_report`, `patrol_plan_get`). Human-reviewed fields (whitelist, "
        "objective, gpus, seed, project_root) are immutable after approve. "
        "Config exploration MUST go through patrol_enqueue (whitelist overrides only) — "
        "never patrol_plan_revise. GPU packing knobs (`idle_min_free_mb`, "
        "`launch_reserve_mb`, `max_jobs_per_gpu`) may be tuned via "
        "patrol_update_hardware after observing used_gpu_memory_mb in the ops digest "
        "(keep max_jobs_per_gpu=1 until you have a stable sample).\n"
        "Do not use shell/write/edit to change training config or project code.\n"
        "Patrol filesystem access is limited to PATROL_PROJECT_ROOT; "
        "never write under PATROL_FORBIDDEN_WRITE_PREFIXES paths.\n"
        "Do not re-read project source — ops digest + explore_history are in the briefing.\n"
        "Before enqueue: read explore_history (prior overrides/effective configs, "
        "metrics, Δ vs baseline, "
        "hypotheses, outcomes). Prefer forking from explore_history.global_best (or baseline). "
        "Do not repeat overrides that already failed or regressed.\n"
        "If any run has next=await_pi, you may enqueue — but still prefer global_best as parent "
        "unless the await_pi run is itself the best.\n"
        "Explore must aim to beat baseline / global best on the primary metric. "
        "If digest lists `direction_exhausted`, you MUST change knobs/logic — do not "
        "keep the same key set.\n"
        "Avoid absurd values (e.g. huge batch_size); sanity bounds may reject them.\n"
        "If a knob is missing from whitelist, do NOT revise the plan — stay within "
        "the approved whitelist "
        "(expanding whitelist requires a new session / human re-approve before run).\n"
        "Enqueue when queue has capacity (see digest `queue_len` / `queue_capacity`). "
        "New enqueue from the same parent replaces its pending queued siblings. "
        "If `enqueue_backpressure=true`, wait for launch/completion before enqueueing more.\n"
        "Do not invoke patrol_run_tick with pi=true from inside this patrol.\n\n" + briefing
    )
