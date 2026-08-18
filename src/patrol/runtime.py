"""Session runtime — wake by schedule, run skill on_tick, build briefing, optional Pi."""

from __future__ import annotations

import json
import os

from patrol.env import env_get
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from patrol.schedule import apply_triggers, ensure_schedule, sleep_remaining
from patrol.session import SessionStore
from patrol.skills import get_skill
from patrol.transcript import append_event, archive_text
from patrol.changes import record_change
from patrol.guardrails import get_project_boundary
from patrol.timefmt import format_cst

ORIGINAL_BRIEF_MAX_CHARS = 12000


def _original_brief_section(store: SessionStore) -> str:
    text = (store.load_brief() or "").strip()
    if not text:
        return "_(no original brief)_"
    if len(text) > ORIGINAL_BRIEF_MAX_CHARS:
        return (
            text[:ORIGINAL_BRIEF_MAX_CHARS].rstrip()
            + f"\n\n_(truncated; {len(text)} chars total)_"
        )
    return text


def _roll_think_dir(think_dir: Path, *, keep: int = 5) -> None:
    if not think_dir.is_dir():
        return
    files = sorted(think_dir.glob("patrol_briefing_*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def build_briefing(store: SessionStore) -> str:
    plan = store.load_plan()
    meta = store.load_meta()
    sch = store.load_schedule()
    lines = [
        f"# Patrol briefing — session `{store.session_id}`",
        "",
        f"- status: `{meta.status if meta else '?'}`",
        f"- generated_at: `{format_cst()}`",
        f"- next_wake_at: `{format_cst(sch.next_wake_at) if sch.next_wake_at else '-'}`",
        f"- current_interval_sec: `{sch.current_interval_sec or sch.initial_interval_sec}`",
        "",
        "## Goal",
        (plan.goal if plan else ""),
        "",
        "## Original brief",
        _original_brief_section(store),
        "",
        "## Success criteria",
        (plan.success_criteria if plan else ""),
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
        lines += ["## Available tools", *tools, ""]
    lines += [
        "## Rules",
        "- Stay within the approved plan and skill configs.",
        "- Record meaningful actions; prefer config/scripted ops over ad-hoc destructive changes.",
        "- If schedule should change, explain why (runtime will also auto-adjust from triggers).",
    ]
    return "\n".join(lines) + "\n"


def summarize_tick_result(result: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
    from patrol.tool_summary import summarize_tick

    return summarize_tick(result, full=full)


def run_session_tick(store: SessionStore, *, invoke_pi: bool = False) -> dict[str, Any]:
    plan = store.load_plan()
    meta = store.load_meta()
    if plan is None or meta is None:
        raise RuntimeError("session missing plan/meta")
    if meta.status not in ("approved", "running"):
        raise RuntimeError(f"session status={meta.status}; approve/start first")

    meta.status = "running"
    meta.wakeups += 1
    store.save_meta(meta)
    ensure_schedule(store)

    all_actions: list[dict[str, Any]] = []
    all_triggers = []
    for ref in plan.skills:
        skill = get_skill(ref.name)
        latest = store.load_plan()
        live_ref = next((s for s in (latest.skills if latest else []) if s.name == ref.name), ref)
        actions = skill.on_tick(store, live_ref)
        all_actions.extend(actions)
        # reload again — on_tick may persist config updates (e.g. download last_status)
        latest2 = store.load_plan()
        live_ref2 = next((s for s in (latest2.skills if latest2 else []) if s.name == ref.name), live_ref)
        all_triggers.extend(skill.triggers(store, live_ref2))

    briefing = build_briefing(store)
    ts = time.strftime("%Y%m%d-%H%M%S")
    brief_path: Path | None = None
    if store.is_debug:
        brief_path = store.ensure_subdir("debug") / "think" / f"patrol_briefing_{ts}.md"
        brief_path.parent.mkdir(parents=True, exist_ok=True)
        brief_path.write_text(briefing, encoding="utf-8")
        _roll_think_dir(brief_path.parent, keep=int(env_get("PATROL_KEEP_THINK", "5")))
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
        summary=f"wakeup#{meta.wakeups} actions={len(all_actions)} triggers={[t.name for t in all_triggers]}",
        payload={"actions": all_actions, "triggers": [t.__dict__ for t in all_triggers]},
    )

    pi_result = None
    if invoke_pi:
        pi_result = _maybe_run_pi(store, briefing)

    sch = apply_triggers(store, all_triggers)
    # wall budget
    if meta.approved_at and (time.time() - meta.approved_at) / 3600.0 >= plan.budgets.max_wall_hours:
        meta.status = "stopped"
        meta.stopped_reason = "max_wall_hours"
        store.save_meta(meta)
    if meta.wakeups >= plan.budgets.max_wakeups:
        meta.status = "stopped"
        meta.stopped_reason = "max_wakeups"
        store.save_meta(meta)

    from patrol.token_usage import ensure_token_usage_summary

    ensure_token_usage_summary(store)

    notify_result = None
    try:
        from patrol.notify import try_notify_if_drained_on_tick

        notify_result = try_notify_if_drained_on_tick(store)
    except Exception:  # noqa: BLE001
        notify_result = None

    return {
        "session_id": store.session_id,
        "wakeups": meta.wakeups,
        "actions": all_actions,
        "triggers": [t.__dict__ for t in all_triggers],
        "next_wake_at": sch.next_wake_at,
        "interval_sec": sch.current_interval_sec,
        "briefing_path": str(brief_path) if brief_path else None,
        "pi": pi_result,
        "status": meta.status,
        "notify": notify_result,
    }


def run_session_daemon(store: SessionStore, *, invoke_pi: bool = True) -> None:
    state_dir = store.dir
    pid_path = state_dir / "daemon.pid"
    stop_path = state_dir / "STOP"
    pid_path.write_text(str(os.getpid()), encoding="utf-8")
    if stop_path.exists():
        stop_path.unlink()

    def _handle_stop(signum, frame):  # noqa: ANN001, ARG001
        stop_path.write_text("1", encoding="utf-8")

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    try:
        while True:
            if stop_path.exists():
                break
            meta = store.load_meta()
            if meta and meta.status == "stopped":
                break
            result = run_session_tick(store, invoke_pi=invoke_pi)
            print(json.dumps({"tick": result}, ensure_ascii=False), flush=True)
            if result.get("status") == "stopped":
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
    meta = store.load_meta()
    if meta and meta.status == "running":
        meta.status = "stopped"
        meta.stopped_reason = "daemon_stop"
        store.save_meta(meta)
    if not pid_path.exists():
        return "no daemon.pid; STOP flag written"
    try:
        pid = int(pid_path.read_text(encoding="utf-8").strip())
        os.kill(pid, signal.SIGTERM)
        return f"sent SIGTERM to {pid}"
    except Exception as exc:  # noqa: BLE001
        return f"STOP written; kill failed: {exc}"


def resume_session_daemon(store: SessionStore, *, invoke_pi: bool = True, foreground: bool = False) -> dict[str, Any]:
    """Resume a stopped or interrupted supervision task daemon."""
    meta = store.load_meta()
    if meta is None:
        raise RuntimeError("session missing meta")
    if meta.status == "drafting":
        raise RuntimeError("cannot resume drafting session; approve first")

    stop_path = store.dir / "STOP"
    if stop_path.exists():
        stop_path.unlink()

    if meta.status == "stopped" and meta.stopped_reason in (None, "daemon_stop", "manual"):
        meta.status = "running"
        meta.stopped_reason = None
        store.save_meta(meta)
    elif meta.status == "approved":
        meta.status = "running"
        store.save_meta(meta)

    pid_path = store.dir / "daemon.pid"
    if pid_path.exists():
        try:
            pid = int(pid_path.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
            sch = store.load_schedule()
            return {
                "status": "already_running",
                "pid": pid,
                "session_id": store.session_id,
                "next_wake_at": sch.next_wake_at,
            }
        except (ProcessLookupError, ValueError, OSError):
            pid_path.unlink(missing_ok=True)

    if foreground:
        run_session_daemon(store, invoke_pi=invoke_pi)
        return {"status": "foreground_finished", "session_id": store.session_id}

    log = store.ensure_subdir("debug") / "patrol.log" if store.is_debug else store.dir / "patrol.log"
    if store.is_debug:
        log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "patrol.cli", "run", "start", "--session", store.session_id, "--foreground"]
    if not invoke_pi:
        cmd.append("--no-pi")
    env = {
        **os.environ,
        "PYTHONPATH": str(store.root / "src")
        + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""),
    }
    with log.open("a", encoding="utf-8") as fh:
        subprocess.Popen(cmd, cwd=str(store.root), env=env, stdout=fh, stderr=subprocess.STDOUT)
    sch = store.load_schedule()
    return {
        "status": "resumed",
        "session_id": store.session_id,
        "log": str(log),
        "next_wake_at": sch.next_wake_at,
    }


def _maybe_run_pi(store: SessionStore, briefing: str) -> dict[str, Any]:
    """Optional Pi wake using env-configured model/provider (no A800 hardcode)."""
    from patrol.token_usage import ingest_patrol_sessions, snapshot_session_files

    pi_sh = store.root / "scripts" / "pi.sh"
    if not pi_sh.exists():
        return {"status": "skipped", "reason": "no scripts/pi.sh"}
    provider = env_get("PATROL_LLM_PROVIDER") or os.environ.get("PI_PROVIDER") or ""
    model = env_get("PATROL_LLM_MODEL") or os.environ.get("PI_MODEL") or ""
    timeout = int(env_get("PATROL_PI_TIMEOUT_SEC", "600"))
    cmd = ["bash", str(pi_sh), "--print", "--mode", "text", "--thinking", "medium"]
    if provider:
        cmd += ["--provider", provider]
    if model:
        cmd += ["--model", model]
    boundary = get_project_boundary(store)
    patrol_env = {
        **os.environ,
        "no_proxy": os.environ.get("no_proxy", "127.0.0.1,localhost"),
        "PATROL_MODE": "1",
    }
    if boundary is not None:
        patrol_env["PATROL_PROJECT_ROOT"] = str(boundary)
    prompt = (
        "You are on patrol for an approved session. Follow the briefing.\n"
        "Use patrol tools only (`patrol_enqueue`, `patrol_queue_cancel`, `patrol_update_hardware`, "
        "`patrol_report`, `patrol_plan_get`). "
        "Human-reviewed fields (whitelist, objective, gpus, seed, project_root) are immutable after approve. "
        "Config exploration MUST go through patrol_enqueue (whitelist overrides only) — never patrol_plan_revise. "
        "GPU packing knobs (`idle_min_free_mb`, `launch_reserve_mb`, `max_jobs_per_gpu`) may be tuned via "
        "patrol_update_hardware after observing used_gpu_memory_mb in the ops digest "
        "(keep max_jobs_per_gpu=1 until you have a stable sample).\n"
        "Do not use shell/write/edit to change training config or project code.\n"
        "Patrol filesystem access is limited to PATROL_PROJECT_ROOT; "
        "never write under PATROL_FORBIDDEN_WRITE_PREFIXES paths.\n"
        "Do not re-read project source — Original brief + ops digest + explore_history are in the briefing.\n"
        "Follow the Original brief (explore order, one whitelist key per trial, allowed values).\n"
        "Enqueue a single-factor override set relative to the seed/defaults — do not inherit parent overrides.\n"
        "Queued siblings from the same parent stay queued; do not assume they are replaced.\n"
        "If queued items conflict with the Original brief or already-regressed directions, "
        "cancel them with patrol_queue_cancel (queued only; never kill running) before enqueueing more.\n"
        "Respect max_new_variants_per_tick from the approved explore config.\n"
        "Before enqueue: read explore_history (prior overrides/effective configs, metrics, Δ vs baseline, "
        "hypotheses, outcomes). Prefer forking from explore_history.global_best (or baseline). "
        "Do not repeat overrides that already failed or regressed.\n"
        "If any run has next=await_pi, you may enqueue — but still prefer global_best as parent "
        "unless the await_pi run is itself the best.\n"
        "Explore must aim to beat baseline / global best on the primary metric. "
        "If digest lists `direction_exhausted`, you MUST change knobs/logic — do not keep the same key set.\n"
        "Avoid absurd values (e.g. huge batch_size); sanity bounds may reject them.\n"
        "If a knob is missing from whitelist, do NOT revise the plan — stay within the approved whitelist "
        "(expanding whitelist requires a new session / human re-approve before run).\n"
        "Enqueue when queue has capacity (see digest `queue_len` / `queue_capacity`). "
        "If `enqueue_backpressure=true`, wait for launch/completion or cancel invalid queued runs first.\n"
        "Do not invoke patrol_run_tick with pi=true from inside this patrol.\n\n"
        + briefing
    )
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
