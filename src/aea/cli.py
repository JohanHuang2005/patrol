from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from aea.campaign import dump_campaign_template, load_campaign
from aea.daemon import run_daemon, stop_daemon
from aea.engine import Engine
from aea.plan import plan_approve, plan_get, plan_revise, plan_start
from aea.report_final import generate_report
from aea.runtime import run_session_daemon, run_session_tick, stop_session_daemon
from aea.schedule import set_interval
from aea.session import SessionStore
from aea.skills import list_skills
from aea.thinker import run_pi_patrol_once


def project_root() -> Path:
    """Repo root (contains scripts/, .pi/, records/), not python/ package root."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "scripts" / "aea.sh").is_file() and (p / ".pi").is_dir():
            return p
    return here.parents[3]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aea",
        description="AEA — periodic agent sessions with pluggable skills (NL plan → approve → run).",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    # ---- new session/plan API ----
    plan_p = sub.add_parser("plan", help="Natural-language plan lifecycle")
    plan_sub = plan_p.add_subparsers(dest="plan_cmd", required=True)

    ps = plan_sub.add_parser("start", help="Draft a plan from natural language")
    ps.add_argument("--text", required=True)
    ps.add_argument("--skill", action="append", dest="skills", default=None)
    ps.add_argument("--project-root", default=None)
    ps.add_argument("--workdir", default=None)

    pr = plan_sub.add_parser("revise", help="Revise an existing draft plan")
    pr.add_argument("--session", required=True)
    pr.add_argument("--text", required=True)
    pr.add_argument("--skill", action="append", dest="skills", default=None)

    pa = plan_sub.add_parser("approve", help="Approve plan")
    pa.add_argument("--session", required=True)

    pg = plan_sub.add_parser("get", help="Show plan/session")
    pg.add_argument("--session", required=True)

    skills_p = sub.add_parser("skills", help="List available skills")

    run_p = sub.add_parser("run", help="Run an approved session")
    run_sub = run_p.add_subparsers(dest="run_cmd", required=True)
    rs = run_sub.add_parser("start", help="Start session daemon (schedule-based wake)")
    rs.add_argument("--session", required=True)
    rs.add_argument("--foreground", action="store_true")
    rs.add_argument("--no-pi", action="store_true", help="Only skill on_tick, do not spawn Pi")

    rt = run_sub.add_parser("tick", help="Single wakeup tick")
    rt.add_argument("--session", required=True)
    rt.add_argument("--pi", action="store_true")

    rst = run_sub.add_parser("stop", help="Stop session daemon")
    rst.add_argument("--session", required=True)

    sched = sub.add_parser("schedule", help="Adjust session schedule")
    sched.add_argument("--session", required=True)
    sched.add_argument("--interval-sec", type=int, required=True)
    sched.add_argument("--reason", default="manual")
    sched.add_argument("--wake-now", action="store_true")

    rep = sub.add_parser("report", help="Generate final md/txt (+ optional canvas)")
    rep.add_argument("--session", required=True)

    sess = sub.add_parser("session", help="Session status")
    sess.add_argument("--session", required=True)

    # ---- legacy campaign API (kept for Experiment-skill / import) ----
    init_p = sub.add_parser("init", help="[legacy] Write a campaign YAML template")
    init_p.add_argument("--out", type=Path, required=True)

    start_p = sub.add_parser(
        "start",
        help="[legacy] Campaign patrol daemon (prefer: aea plan/run)",
    )
    start_p.add_argument("--campaign", type=Path, required=True)
    start_p.add_argument("--foreground", action="store_true")
    start_p.add_argument("--dry-launch", action="store_true")

    tick_p = sub.add_parser("tick", help="[legacy/Pi] campaign ops tick")
    tick_p.add_argument("--campaign", type=Path, required=True)
    tick_p.add_argument("--dry-launch", action="store_true")
    tick_p.add_argument("--sync", action="store_true")

    patrol_p = sub.add_parser("patrol-once", help="[legacy] tick+Pi once")
    patrol_p.add_argument("--campaign", type=Path, required=True)
    patrol_p.add_argument("--dry-launch", action="store_true")

    enq_p = sub.add_parser("enqueue", help="[legacy] enqueue explore overrides")
    enq_p.add_argument("--campaign", type=Path, required=True)
    enq_p.add_argument("--from-run", required=True)
    enq_p.add_argument("--override", action="append", default=[], dest="overrides")
    enq_p.add_argument("--hypothesis", default="")

    status_p = sub.add_parser("status", help="[legacy] campaign status")
    status_p.add_argument("--campaign", type=Path, required=True)

    stop_p = sub.add_parser("stop", help="[legacy] stop campaign daemon")
    stop_p.add_argument("--campaign", type=Path, required=True)

    return p


def _open_session(root: Path, session_id: str) -> SessionStore:
    return SessionStore.open(root, session_id)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = project_root()

    if args.cmd == "skills":
        for info in list_skills():
            print(f"{info.name}\t{info.title}\t{info.description}")
        return 0

    if args.cmd == "plan":
        if args.plan_cmd == "start":
            store = plan_start(
                root,
                args.text,
                skills=args.skills,
                workdir=args.workdir,
                project_root=args.project_root,
            )
            print(json.dumps(plan_get(store), ensure_ascii=False, indent=2))
            print(f"\nsession={store.session_id}")
            print(f"dir={store.dir}")
            print(f"plan_md={store.plan_md_path}")
            return 0
        store = _open_session(root, args.session)
        if args.plan_cmd == "revise":
            plan_revise(store, args.text, skills=args.skills)
            print(json.dumps(plan_get(store), ensure_ascii=False, indent=2))
            return 0
        if args.plan_cmd == "approve":
            plan_approve(store)
            print(f"approved session={store.session_id}")
            return 0
        if args.plan_cmd == "get":
            print(json.dumps(plan_get(store), ensure_ascii=False, indent=2))
            return 0
        return 1

    if args.cmd == "run":
        store = _open_session(root, args.session)
        if args.run_cmd == "tick":
            result = run_session_tick(store, invoke_pi=bool(args.pi))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.run_cmd == "stop":
            print(stop_session_daemon(store))
            return 0
        if args.run_cmd == "start":
            invoke_pi = not bool(args.no_pi)
            if args.foreground:
                run_session_daemon(store, invoke_pi=invoke_pi)
                return 0
            # background via nohup
            py = sys.executable
            log = store.dir / "patrol.log"
            cmd = [
                py,
                "-m",
                "aea.cli",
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

    if args.cmd == "report":
        store = _open_session(root, args.session)
        out = generate_report(store)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "session":
        store = _open_session(root, args.session)
        print(json.dumps(plan_get(store), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "init":
        dump_campaign_template(args.out)
        print(f"wrote {args.out}")
        return 0

    # legacy campaign commands
    camp_path = args.campaign.resolve()
    spec = load_campaign(camp_path)
    if spec.project_root and not Path(spec.project_root).is_absolute():
        spec.project_root = str((root / spec.project_root).resolve())

    if args.cmd == "tick":
        engine = Engine(spec, root)
        status = engine.tick(dry_launch=bool(args.dry_launch), sync=bool(args.sync))
        print(f"status={status}")
        return 0

    if args.cmd == "patrol-once":
        engine = Engine(spec, root)
        engine.tick(dry_launch=bool(args.dry_launch), sync=False)
        state = engine.store.load()
        out = run_pi_patrol_once(
            aea_root=root,
            campaign_yaml=camp_path,
            spec=spec,
            report_dir=engine.report_dir,
            state=state,
            chat_log=engine.chat_log,
            timeout_sec=int(spec.patrol.timeout_sec),
        )
        print(f"patrol={out.status} {out.message}")
        return 0 if out.status in ("ran", "skipped_busy") else 1

    if args.cmd == "enqueue":
        engine = Engine(spec, root)
        child = engine.enqueue(
            from_run_id=args.from_run,
            overrides=list(args.overrides or []),
            hypothesis=str(args.hypothesis or ""),
        )
        if child is None:
            print("enqueue skipped/rejected (see decisions.jsonl)")
            return 1
        print(f"enqueued={child.run_id}")
        return 0

    if args.cmd == "status":
        engine = Engine(spec, root)
        state = engine.load_or_init()
        print(f"campaign={spec.name}")
        print(f"state={engine.store.path}")
        print(f"report_dir={engine.report_dir}")
        print(f"patrol_interval_sec={spec.patrol_interval_sec()}")
        print(f"stopped={state.stopped} reason={state.stopped_reason}")
        print(f"runs={len(state.runs)} queued={len(state.queue_order)} launched={state.launched_runs}")
        status_md = engine.report_dir / "status.md"
        if status_md.exists():
            print("--- status.md (head) ---")
            print("\n".join(status_md.read_text(encoding="utf-8").splitlines()[:40]))
        return 0

    if args.cmd == "stop":
        print(stop_daemon(spec, root))
        return 0

    if args.cmd == "start":
        if args.foreground:
            run_daemon(
                spec,
                root,
                campaign_yaml=camp_path,
                dry_launch=bool(args.dry_launch),
            )
            return 0
        session = f"aea_patrol_{spec.name}"
        dry = "--dry-launch" if args.dry_launch else ""
        py = sys.executable
        inner = (
            f"cd {root} && PYTHONPATH={root / 'src'} {py} -m aea.cli start "
            f"--campaign {camp_path} --foreground {dry}"
        )
        try:
            subprocess.run(
                ["tmux", "new-session", "-d", "-s", session, inner],
                check=True,
                capture_output=True,
                text=True,
            )
            print(f"started tmux session {session} (legacy campaign patrol)")
            return 0
        except (FileNotFoundError, subprocess.CalledProcessError) as exc:
            print(f"tmux unavailable ({exc}); use --foreground", file=sys.stderr)
            return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
