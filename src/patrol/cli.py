from __future__ import annotations

import argparse
import json
import os

from patrol.env import env_get
import subprocess
import sys
from pathlib import Path

from patrol.plan import plan_approve, plan_get, plan_get_for_cli, plan_revise, plan_start
from patrol.report_final import generate_report
from patrol.runtime import (
    resume_session_daemon,
    run_session_daemon,
    run_session_tick,
    stop_session_daemon,
    summarize_tick_result,
)
from patrol.schedule import set_interval
from patrol.session import SessionStore
from patrol.skills import configure_skill_paths, list_skills
from patrol.skills.discovery import skill_source


def project_root() -> Path:
    """Repo root (contains scripts/, .pi/, records/)."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "scripts" / "patrol.sh").is_file() and (p / ".pi").is_dir():
            return p
    return here.parents[3]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="patrol",
        description="patrol — NL plan → human approve → skill runtime (no legacy campaign CLI).",
    )
    p.add_argument(
        "--skill-path",
        action="append",
        default=[],
        dest="global_skill_paths",
        help="Extra directory of customer skills (repeatable; also PATROL_SKILL_PATHS / ~/.patrol/skills)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    # NOTE: top-level commands include enqueue, update-hardware, attach, …

    plan_p = sub.add_parser("plan", help="Natural-language plan lifecycle")
    plan_sub = plan_p.add_subparsers(dest="plan_cmd", required=True)

    ps = plan_sub.add_parser("start", help="Draft a plan from natural language")
    ps.add_argument("--text", required=True)
    ps.add_argument("--skill", action="append", dest="skills", default=None)
    ps.add_argument("--skill-path", action="append", default=[], dest="skill_paths")
    ps.add_argument("--project-root", default=None)
    ps.add_argument("--workdir", default=None)
    ps.add_argument(
        "--records-mode",
        choices=["normal", "debug"],
        default=None,
        help="Pin session records layout (default: PATROL_RECORDS_MODE or normal)",
    )

    pr = plan_sub.add_parser("revise", help="Revise an existing draft plan")
    pr.add_argument("--session", required=True)
    pr.add_argument("--text", required=True)
    pr.add_argument("--skill", action="append", dest="skills", default=None)

    pa = plan_sub.add_parser("approve", help="Approve plan (freeze configs)")
    pa.add_argument("--session", required=True)

    pg = plan_sub.add_parser("get", help="Show plan/session")
    pg.add_argument("--session", required=True)
    pg.add_argument("--full", action="store_true", help="Return complete plan JSON and plan_md")

    sub.add_parser("skills", help="List available skills")
    # Note: use global --skill-path before subcommand, e.g. patrol --skill-path DIR skills


    run_p = sub.add_parser("run", help="Run an approved session")
    run_sub = run_p.add_subparsers(dest="run_cmd", required=True)
    rs = run_sub.add_parser("start", help="Start session daemon")
    rs.add_argument("--session", required=True)
    rs.add_argument("--foreground", action="store_true")
    rs.add_argument("--no-pi", action="store_true")

    rt = run_sub.add_parser("tick", help="Single wakeup tick")
    rt.add_argument("--session", required=True)
    rt.add_argument("--pi", action="store_true")
    rt.add_argument("--full", action="store_true", help="Return complete tick payload")

    rst = run_sub.add_parser("stop", help="Stop session daemon")
    rst.add_argument("--session", required=True)

    rr = run_sub.add_parser("resume", help="Resume a stopped or interrupted supervision task")
    rr.add_argument("--session", required=True)
    rr.add_argument("--foreground", action="store_true")
    rr.add_argument("--no-pi", action="store_true")

    enq = sub.add_parser("enqueue", help="Enqueue whitelist overrides from a parent run")
    enq.add_argument("--session", required=True)
    enq.add_argument("--from-run", required=True, help="Parent run_id (often status next=await_pi)")
    enq.add_argument(
        "--override",
        action="append",
        default=[],
        dest="overrides",
        help="Whitelist override key=value (repeatable)",
    )
    enq.add_argument("--hypothesis", default="", help="Short reason for this explore step")

    qc = sub.add_parser(
        "queue-cancel",
        help="Cancel a queued run (does not kill running)",
    )
    qc.add_argument("--session", required=True)
    qc.add_argument("--run-id", required=True, help="Queued run_id to drop")
    qc.add_argument("--reason", default="cancelled_by_pi", help="Why this queued item is invalid")

    uh = sub.add_parser(
        "update-hardware",
        help="Update GPU packing hardware knobs (post-approve; does not touch whitelist/seed/gpus)",
    )
    uh.add_argument("--session", required=True)
    uh.add_argument("--idle-min-free-mb", type=int, default=None)
    uh.add_argument("--launch-reserve-mb", type=int, default=None)
    uh.add_argument(
        "--max-jobs-per-gpu",
        default=None,
        help="Integer, or 'null'/'none' to disable per-GPU job cap (memory-only packing)",
    )
    uh.add_argument("--idle-util-pct", type=int, default=None)
    uh.add_argument("--idle-mem-mb", type=int, default=None)
    uh.add_argument("--max-queue-depth", type=int, default=None)

    att = sub.add_parser("attach", help="Attach an existing run directory to a session")
    att.add_argument("--session", required=True)
    att.add_argument("--run-dir", required=True)
    att.add_argument("--gpu", type=int, default=None)
    att.add_argument("--label", default=None)

    sched = sub.add_parser("schedule", help="Adjust session schedule")
    sched.add_argument("--session", required=True)
    sched.add_argument("--interval-sec", type=int, required=True)
    sched.add_argument("--reason", default="manual")
    sched.add_argument("--wake-now", action="store_true")

    rep = sub.add_parser("report", help="Generate final md/txt (+ optional canvas)")
    rep.add_argument("--session", required=True)

    tok = sub.add_parser("token", help="Token usage tracking")
    tok_sub = tok.add_subparsers(dest="token_cmd", required=True)
    tok_sync = tok_sub.add_parser("sync", help="Backfill token usage from Pi session logs")
    tok_sync.add_argument("--session", required=True)

    sess = sub.add_parser("session", help="Session status")
    sess.add_argument("--session", required=True)

    rec = sub.add_parser("records", help="Manage records/ sessions")
    rec_sub = rec.add_subparsers(dest="records_cmd", required=True)
    rc = rec_sub.add_parser("cleanup", help="Clean old/failed/dry sessions and bulky logs")
    rc.add_argument("--apply", action="store_true", help="Actually delete/trim (default is dry-run)")
    rc.add_argument("--max-age-days", type=float, default=30.0)
    rc.add_argument("--no-failed", action="store_true")
    rc.add_argument("--no-stopped", action="store_true")
    rc.add_argument("--no-dry", action="store_true")
    rc.add_argument("--no-trim-logs", action="store_true")
    rc.add_argument("--patrol-log-max-mb", type=float, default=20.0)
    rc.add_argument("--keep-think", type=int, default=5)

    ntf = sub.add_parser("notify", help="Drain / mentor notifications")
    ntf_sub = ntf.add_subparsers(dest="notify_cmd", required=True)
    ns = ntf_sub.add_parser("status", help="Show drain / notify state")
    ns.add_argument("--session", required=False, default=None)
    ns.add_argument("--refresh", action="store_true", help="Refresh run metrics before status")
    nw = ntf_sub.add_parser("watch", help="Watch until drained then notify")
    nw.add_argument("--session", required=False, default=None)
    nw.add_argument("--poll-sec", type=float, default=None)
    nw.add_argument("--timeout-sec", type=float, default=None)
    nw.add_argument(
        "--background",
        action="store_true",
        help="Spawn detached watcher and return immediately",
    )
    nw.add_argument("--force", action="store_true", help="Re-send even if already notified")
    nt = ntf_sub.add_parser("test", help="Send an immediate test notification")
    nt.add_argument("--session", required=False, default=None)
    nt.add_argument("--message", default="")
    nsend = ntf_sub.add_parser("send", help="Notify if session workloads are drained")
    nsend.add_argument("--session", required=False, default=None)
    nsend.add_argument("--force", action="store_true")
    nsend.add_argument("--no-refresh", action="store_true")

    # Thin outer intents for Cursor/Codex caller skill (start / report / stop)
    sup = sub.add_parser("supervise", help="Outer intents: start | report | stop")
    sup_sub = sup.add_subparsers(dest="supervise_cmd", required=True)
    ss = sup_sub.add_parser("start", help="Draft plan, print review fields, optionally approve+daemon")
    ss.add_argument("--text", required=True)
    ss.add_argument("--skill", action="append", dest="skills", default=None)
    ss.add_argument("--skill-path", action="append", default=[], dest="skill_paths")
    ss.add_argument("--project-root", default=None)
    ss.add_argument("--workdir", default=None)
    ss.add_argument("--records-mode", choices=["normal", "debug"], default=None)
    ss.add_argument(
        "--approve",
        action="store_true",
        help="Approve after draft (ONLY after human confirmed review fields)",
    )
    ss.add_argument(
        "--daemon",
        action="store_true",
        help="With --approve, start background daemon",
    )
    ss.add_argument("--no-pi", action="store_true")
    sr = sup_sub.add_parser("report", help="Generate progress/results report.md")
    sr.add_argument("--session", required=False, default=None)
    sst = sup_sub.add_parser("stop", help="Stop session daemon")
    sst.add_argument("--session", required=False, default=None)

    return p


def _resolve_session_id(explicit: str | None) -> str:
    sid = (explicit or env_get("PATROL_ACTIVE_SESSION") or "").strip()
    if not sid:
        raise SystemExit("error: --session required (or set PATROL_ACTIVE_SESSION)")
    return sid


def _open_session(root: Path, session_id: str) -> SessionStore:
    return SessionStore.open(root, session_id)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = project_root()
    paths = list(getattr(args, "global_skill_paths", None) or []) + list(
        getattr(args, "skill_paths", None) or []
    )
    if paths:
        configure_skill_paths(paths)

    if args.cmd == "skills":
        for info in list_skills():
            src = info.source or skill_source(info.name) or "-"
            caps = ",".join(info.capabilities or []) or "-"
            print(f"{info.name}\t{info.title}\t{src}\t{caps}\t{info.description}")
        return 0

    if args.cmd == "plan":
        if args.plan_cmd == "start":
            store = plan_start(
                root,
                args.text,
                skills=args.skills,
                workdir=args.workdir,
                project_root=args.project_root,
                records_mode=args.records_mode,
            )
            print(store.render_plan_md())
            print(f"\n---\nsession={store.session_id}")
            print(f"dir={store.dir}")
            print(f"records_mode={store.records_mode}")
            print("Next: review plan → `patrol plan revise --session ...` or `patrol plan approve --session ...`")
            return 0
        store = _open_session(root, args.session)
        if args.plan_cmd == "revise":
            plan_revise(store, args.text, skills=args.skills)
            print(store.render_plan_md())
            print(f"\n---\nsession={store.session_id} version={store.load_plan().version if store.load_plan() else '?'}")
            return 0
        if args.plan_cmd == "approve":
            plan_approve(store)
            print(f"approved session={store.session_id}")
            print("Next: `patrol run tick --session ...` or `patrol run start --session ... --foreground`")
            return 0
        if args.plan_cmd == "get":
            print(json.dumps(plan_get_for_cli(store, full=bool(args.full)), ensure_ascii=False, indent=2))
            return 0
        return 1

    if args.cmd == "run":
        store = _open_session(root, args.session)
        if args.run_cmd == "tick":
            result = run_session_tick(store, invoke_pi=bool(args.pi))
            print(json.dumps(summarize_tick_result(result, full=bool(args.full)), ensure_ascii=False, indent=2))
            return 0
        if args.run_cmd == "stop":
            msg = stop_session_daemon(store)
            from patrol.notify import maybe_start_watch_after_stop

            watch = maybe_start_watch_after_stop(store)
            print(
                json.dumps(
                    {"ok": True, "session_id": store.session_id, "result": msg, "notify_watch": watch},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if args.run_cmd == "resume":
            out = resume_session_daemon(
                store,
                invoke_pi=not bool(args.no_pi),
                foreground=bool(args.foreground),
            )
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        if args.run_cmd == "start":
            invoke_pi = not bool(args.no_pi)
            if args.foreground:
                run_session_daemon(store, invoke_pi=invoke_pi)
                return 0
            py = sys.executable
            log = (
                store.ensure_subdir("debug") / "patrol.log"
                if store.is_debug
                else store.dir / "patrol.log"
            )
            log.parent.mkdir(parents=True, exist_ok=True)
            cmd = [
                py,
                "-m",
                "patrol.cli",
                "run",
                "start",
                "--session",
                store.session_id,
                "--foreground",
            ]
            if args.no_pi:
                cmd.append("--no-pi")
            env = {
                **os.environ,
                "PYTHONPATH": str(root / "src")
                + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""),
            }
            with log.open("a", encoding="utf-8") as fh:
                subprocess.Popen(cmd, cwd=str(root), env=env, stdout=fh, stderr=subprocess.STDOUT)
            print(f"started background session={store.session_id} log={log}")
            return 0
        return 1

    if args.cmd == "enqueue":
        from patrol.session_engine import engine_for_session

        store = _open_session(root, args.session)
        overrides = list(args.overrides or [])
        if not overrides:
            print("error: provide at least one --override key=value", file=sys.stderr)
            return 2
        engine = engine_for_session(store)
        child = engine.enqueue(
            from_run_id=args.from_run,
            overrides=overrides,
            hypothesis=str(args.hypothesis or ""),
        )
        if child is None:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "session": store.session_id,
                        "from_run": args.from_run,
                        "overrides": overrides,
                        "hint": "check journal.jsonl trial events for skip/reject reason "
                        "(direction_exhausted, sanity_bounds, queue_backpressure, …)",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1
        print(
            json.dumps(
                {
                    "ok": True,
                    "session": store.session_id,
                    "from_run": args.from_run,
                    "child_run_id": child.run_id,
                    "status": child.status,
                    "overrides": overrides,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "queue-cancel":
        from patrol.session_engine import engine_for_session

        store = _open_session(root, args.session)
        engine = engine_for_session(store)
        rec = engine.cancel_queued(
            run_id=str(args.run_id),
            reason=str(args.reason or "cancelled_by_pi"),
        )
        if rec is None:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "session": store.session_id,
                        "run_id": args.run_id,
                        "hint": "only queued runs can be cancelled; check journal.jsonl (not_queued)",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1
        print(
            json.dumps(
                {
                    "ok": True,
                    "session": store.session_id,
                    "run_id": rec.run_id,
                    "status": rec.status,
                    "next_action": rec.next_action,
                    "reason": rec.terminal_reason,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "update-hardware":
        from patrol.hardware_update import update_hardware

        store = _open_session(root, args.session)
        updates: dict = {}
        if args.idle_min_free_mb is not None:
            updates["idle_min_free_mb"] = args.idle_min_free_mb
        if args.launch_reserve_mb is not None:
            updates["launch_reserve_mb"] = args.launch_reserve_mb
        if args.max_jobs_per_gpu is not None:
            raw = str(args.max_jobs_per_gpu).strip().lower()
            updates["max_jobs_per_gpu"] = None if raw in ("null", "none") else int(raw)
        if args.idle_util_pct is not None:
            updates["idle_util_pct"] = args.idle_util_pct
        if args.idle_mem_mb is not None:
            updates["idle_mem_mb"] = args.idle_mem_mb
        if args.max_queue_depth is not None:
            updates["max_queue_depth"] = args.max_queue_depth
        if not updates:
            print(
                "error: provide at least one hardware flag "
                "(--launch-reserve-mb / --max-jobs-per-gpu / --idle-min-free-mb / …)",
                file=sys.stderr,
            )
            return 2
        try:
            result = update_hardware(store, updates)
        except (ValueError, RuntimeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "attach":
        from patrol.queue import attach_existing
        from patrol.session_engine import engine_for_session

        store = _open_session(root, args.session)
        engine = engine_for_session(store)
        state = engine.load_or_init()
        rec = attach_existing(
            state,
            run_dir=Path(args.run_dir),
            label=args.label,
            gpu=args.gpu,
        )
        engine.store.save(state)
        print(
            json.dumps(
                {
                    "ok": True,
                    "session": store.session_id,
                    "run_id": rec.run_id,
                    "run_dir": rec.run_dir,
                    "status": rec.status,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "schedule":
        store = _open_session(root, args.session)
        sch = set_interval(
            store,
            args.interval_sec,
            reason=args.reason,
            wake_now=bool(args.wake_now),
        )
        print(json.dumps(sch.to_dict(), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "token":
        from patrol.token_usage import sync_session_token_usage

        store = _open_session(root, args.session)
        if args.token_cmd == "sync":
            out = sync_session_token_usage(store)
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        return 1

    if args.cmd == "report":
        store = _open_session(root, args.session)
        out = generate_report(store)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "session":
        store = _open_session(root, args.session)
        print(json.dumps(plan_get(store), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "records":
        from patrol.records_cleanup import apply_cleanup, plan_cleanup

        if args.records_cmd == "cleanup":
            records_root = root / "records"
            plan = plan_cleanup(
                records_root,
                dry_run=not bool(args.apply),
                max_age_days=float(args.max_age_days),
                include_failed=not bool(args.no_failed),
                include_stopped=not bool(args.no_stopped),
                include_dry=not bool(args.no_dry),
                trim_logs=not bool(args.no_trim_logs),
                patrol_log_max_mb=float(args.patrol_log_max_mb),
                keep_think=int(args.keep_think),
            )
            out = apply_cleanup(records_root, plan)
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        return 1

    if args.cmd == "notify":
        return _cmd_notify(root, args)

    if args.cmd == "supervise":
        return _cmd_supervise(root, args)

    return 1


def _cmd_notify(root: Path, args: argparse.Namespace) -> int:
    from patrol.notify import (
        notify_send_if_drained,
        notify_status,
        notify_test,
        start_watch_background,
        watch_until_drained,
    )

    if args.notify_cmd == "test":
        store = None
        if args.session or env_get("PATROL_ACTIVE_SESSION"):
            try:
                store = _open_session(root, _resolve_session_id(args.session))
            except SystemExit:
                store = None
        out = notify_test(store, message=str(args.message or ""))
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1

    store = _open_session(root, _resolve_session_id(args.session))
    if args.notify_cmd == "status":
        print(json.dumps(notify_status(store, refresh=bool(args.refresh)), ensure_ascii=False, indent=2))
        return 0
    if args.notify_cmd == "watch":
        if args.background:
            out = start_watch_background(store, poll_sec=args.poll_sec)
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0 if out.get("ok") else 1
        out = watch_until_drained(
            store,
            poll_sec=args.poll_sec,
            timeout_sec=args.timeout_sec,
            force=bool(args.force),
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1
    if args.notify_cmd == "send":
        out = notify_send_if_drained(
            store,
            force=bool(args.force),
            refresh=not bool(args.no_refresh),
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1
    return 1


def _cmd_supervise(root: Path, args: argparse.Namespace) -> int:
    """Outer caller intents: start / report / stop."""
    if args.supervise_cmd == "start":
        store = plan_start(
            root,
            args.text,
            skills=args.skills,
            workdir=args.workdir,
            project_root=args.project_root,
            records_mode=args.records_mode,
        )
        plan = store.load_plan()
        review: dict = {}
        skill_rows: list[dict] = []
        if plan:
            for ref in plan.skills:
                skill_rows.append(
                    {
                        "name": ref.name,
                        "source": ref.config.get("skill_source") or skill_source(ref.name) or "",
                    }
                )
                if ref.config.get("project_root") is not None or ref.config.get("whitelist") is not None:
                    obj = ref.config.get("objective") or {}
                    review = {
                        "project_root": ref.config.get("project_root"),
                        "objective": obj,
                        "secondary_metrics": obj.get("secondary_metrics") or [],
                        "whitelist": ref.config.get("whitelist"),
                        "seed": ref.config.get("seed"),
                        "gpus": ref.config.get("gpus"),
                        "skill": ref.name,
                        "skill_source": ref.config.get("skill_source") or skill_source(ref.name) or "",
                    }
                    break
        plan_summary = _short_plan_summary(review, skill_rows, store.session_id)
        out: dict = {
            "ok": True,
            "intent": "start",
            "session_id": store.session_id,
            "dir": str(store.dir),
            "records_mode": store.records_mode,
            "status": "drafting",
            "skills": skill_rows,
            "plan_summary": plan_summary,
            "review_required": review,
            "hint": (
                "STOP for human review of skill/objective/whitelist/seed/gpus/project_root. "
                "Show plan_summary (short). After confirmation, re-run with --approve --daemon "
                "(or: patrol plan approve && patrol run start)."
            ),
        }
        # Full plan_md only in debug — normal callers use plan_summary.
        if store.is_debug:
            out["plan_md"] = store.render_plan_md()
        if args.approve:
            plan_approve(store)
            out["status"] = "approved"
            if args.daemon:
                # Re-enter run start background path
                rc = main(
                    [
                        "run",
                        "start",
                        "--session",
                        store.session_id,
                        *(["--no-pi"] if args.no_pi else []),
                    ]
                )
                out["status"] = "running" if rc == 0 else "approve_ok_daemon_failed"
                out["daemon_rc"] = rc
            out["hint"] = "Approved." + (" Daemon start requested." if args.daemon else " Start daemon with patrol run start.")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        os.environ["PATROL_ACTIVE_SESSION"] = store.session_id
        return 0

    if args.supervise_cmd == "report":
        store = _open_session(root, _resolve_session_id(args.session))
        out = generate_report(store)
        # Also print report body for the outer agent to show the human
        try:
            body = Path(out["report_md"]).read_text(encoding="utf-8")
        except OSError:
            body = ""
        print(json.dumps({**out, "report_preview": body[:8000]}, ensure_ascii=False, indent=2))
        return 0

    if args.supervise_cmd == "stop":
        store = _open_session(root, _resolve_session_id(args.session))
        msg = stop_session_daemon(store)
        from patrol.notify import maybe_start_watch_after_stop

        watch = maybe_start_watch_after_stop(store)
        print(
            json.dumps(
                {"ok": True, "session_id": store.session_id, "result": msg, "notify_watch": watch},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    return 1


def _short_plan_summary(review: dict, skill_rows: list[dict], session_id: str) -> str:
    """Compact human-facing plan for outer agents (avoid dumping full plan_md)."""
    lines = [f"session: {session_id}"]
    if skill_rows:
        for s in skill_rows:
            src = s.get("source") or "-"
            lines.append(f"skill: {s.get('name')} ({src})")
    if not review:
        lines.append("(no experiment review fields yet)")
        return "\n".join(lines)
    obj = review.get("objective") or {}
    lines.append(f"project_root: {review.get('project_root')}")
    lines.append(
        f"primary_metric: {obj.get('primary_metric')} "
        f"(higher_is_better={obj.get('higher_is_better')})"
    )
    secs = review.get("secondary_metrics") or obj.get("secondary_metrics") or []
    if secs:
        names = [s.get("name") if isinstance(s, dict) else s for s in secs]
        lines.append(f"secondary_metrics: {names}")
    lines.append(f"whitelist: {review.get('whitelist')}")
    seed = review.get("seed") or {}
    lines.append(f"seed: slug={seed.get('slug')} seed={seed.get('seed')}")
    lines.append(f"gpus: {review.get('gpus')}")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
