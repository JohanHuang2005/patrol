from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from aea.plan import plan_approve, plan_get, plan_revise, plan_start
from aea.report_final import generate_report
from aea.runtime import run_session_daemon, run_session_tick, stop_session_daemon
from aea.schedule import set_interval
from aea.session import SessionStore
from aea.skills import list_skills


def project_root() -> Path:
    """Repo root (contains scripts/, .pi/, records/)."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "scripts" / "aea.sh").is_file() and (p / ".pi").is_dir():
            return p
    return here.parents[3]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aea",
        description="AEA — NL plan → human approve → skill runtime (no legacy campaign CLI).",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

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

    pa = plan_sub.add_parser("approve", help="Approve plan (freeze configs)")
    pa.add_argument("--session", required=True)

    pg = plan_sub.add_parser("get", help="Show plan/session")
    pg.add_argument("--session", required=True)

    sub.add_parser("skills", help="List available skills")

    run_p = sub.add_parser("run", help="Run an approved session")
    run_sub = run_p.add_subparsers(dest="run_cmd", required=True)
    rs = run_sub.add_parser("start", help="Start session daemon")
    rs.add_argument("--session", required=True)
    rs.add_argument("--foreground", action="store_true")
    rs.add_argument("--no-pi", action="store_true")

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
            print(store.plan_md_path.read_text(encoding="utf-8"))
            print(f"\n---\nsession={store.session_id}")
            print(f"dir={store.dir}")
            print(f"plan_md={store.plan_md_path}")
            print("Next: review plan → `aea plan revise --session ...` or `aea plan approve --session ...`")
            return 0
        store = _open_session(root, args.session)
        if args.plan_cmd == "revise":
            plan_revise(store, args.text, skills=args.skills)
            print(store.plan_md_path.read_text(encoding="utf-8"))
            print(f"\n---\nsession={store.session_id} version={store.load_plan().version if store.load_plan() else '?'}")
            return 0
        if args.plan_cmd == "approve":
            plan_approve(store)
            print(f"approved session={store.session_id}")
            print("Next: `aea run tick --session ...` or `aea run start --session ... --foreground`")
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

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
