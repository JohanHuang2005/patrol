from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from aea.campaign import dump_campaign_template, load_campaign
from aea.daemon import run_daemon, stop_daemon
from aea.engine import Engine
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
        description="AEA — Pi agent lab skills (ops backend). Thinking is done by Pi patrol.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    init_p = sub.add_parser("init", help="Write a campaign YAML template")
    init_p.add_argument("--out", type=Path, required=True)

    start_p = sub.add_parser(
        "start",
        help="唯一值班入口：定时 ops tick + 唤醒 Pi（推荐用 scripts/run.sh）",
    )
    start_p.add_argument("--campaign", type=Path, required=True)
    start_p.add_argument("--foreground", action="store_true")
    start_p.add_argument("--dry-launch", action="store_true")

    tick_p = sub.add_parser(
        "tick",
        help="[内部/Pi skill] 仅运维刷新，不唤醒 Pi。人请用 scripts/run.sh",
    )
    tick_p.add_argument("--campaign", type=Path, required=True)
    tick_p.add_argument("--dry-launch", action="store_true")
    tick_p.add_argument("--sync", action="store_true")

    patrol_p = sub.add_parser(
        "patrol-once",
        help="[调试] 立刻跑一轮 tick+Pi；常态请用 scripts/run.sh",
    )
    patrol_p.add_argument("--campaign", type=Path, required=True)
    patrol_p.add_argument("--dry-launch", action="store_true")

    enq_p = sub.add_parser("enqueue", help="Pi skill: enqueue explore overrides from a parent run")
    enq_p.add_argument("--campaign", type=Path, required=True)
    enq_p.add_argument("--from-run", required=True)
    enq_p.add_argument("--override", action="append", default=[], dest="overrides")
    enq_p.add_argument("--hypothesis", default="")

    status_p = sub.add_parser("status", help="Print campaign status paths / summary")
    status_p.add_argument("--campaign", type=Path, required=True)

    stop_p = sub.add_parser("stop", help="Stop patrol daemon")
    stop_p.add_argument("--campaign", type=Path, required=True)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = project_root()

    if args.cmd == "init":
        dump_campaign_template(args.out)
        print(f"wrote {args.out}")
        return 0

    camp_path = args.campaign.resolve()
    spec = load_campaign(camp_path)
    # Relative project_root is vs AEA repo root (portable campaigns)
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
            f"cd {root} && PYTHONPATH={root / 'python' / 'src'} {py} -m aea.cli start "
            f"--campaign {camp_path} --foreground {dry}"
        )
        try:
            subprocess.run(
                ["tmux", "new-session", "-d", "-s", session, inner],
                check=True,
                capture_output=True,
                text=True,
            )
            print(f"started tmux session {session} (Pi patrol timer)")
            return 0
        except (FileNotFoundError, subprocess.CalledProcessError) as exc:
            print(f"tmux unavailable ({exc}); use --foreground or scripts/pi_patrol.sh", file=sys.stderr)
            return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
