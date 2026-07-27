from __future__ import annotations

import os
import signal
import time
from pathlib import Path

from aea.campaign import CampaignSpec
from aea.engine import Engine
from aea.thinker import run_pi_patrol_once


def run_daemon(
    spec: CampaignSpec,
    project_root: Path,
    *,
    campaign_yaml: Path,
    dry_launch: bool = False,
) -> None:
    """Timer loop: wake Pi agent each interval; skip if previous Pi still busy."""
    engine = Engine(spec, project_root)
    state_dir = spec.resolved_state_dir(project_root)
    pid_path = state_dir / "daemon.pid"
    stop_path = state_dir / "STOP"
    state_dir.mkdir(parents=True, exist_ok=True)
    pid_path.write_text(str(os.getpid()), encoding="utf-8")
    if stop_path.exists():
        stop_path.unlink()

    def _handle_stop(signum, frame):  # noqa: ANN001, ARG001
        stop_path.write_text("1", encoding="utf-8")

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    interval = float(spec.patrol_interval_sec())
    timeout = int(spec.patrol.timeout_sec)

    try:
        while True:
            if stop_path.exists():
                break
            # Ops refresh so Pi briefing sees fresh metrics (cheap, no LLM)
            engine.tick(dry_launch=dry_launch, sync=False)
            state = engine.store.load()
            outcome = run_pi_patrol_once(
                aea_root=project_root,
                campaign_yaml=campaign_yaml,
                spec=spec,
                report_dir=engine.report_dir,
                state=state,
                chat_log=engine.chat_log,
                timeout_sec=timeout,
            )
            print(f"[patrol] {outcome.status}: {outcome.message}", flush=True)
            state = engine.store.load()
            if state and state.stopped:
                break
            remaining = interval
            while remaining > 0:
                if stop_path.exists():
                    return
                step = min(5.0, remaining)
                time.sleep(step)
                remaining -= step
    finally:
        if pid_path.exists():
            pid_path.unlink()


def stop_daemon(spec: CampaignSpec, project_root: Path) -> str:
    state_dir = spec.resolved_state_dir(project_root)
    pid_path = state_dir / "daemon.pid"
    stop_path = state_dir / "STOP"
    stop_path.write_text("1", encoding="utf-8")
    if not pid_path.exists():
        return "no daemon.pid; STOP flag written"
    try:
        pid = int(pid_path.read_text(encoding="utf-8").strip())
        os.kill(pid, signal.SIGTERM)
        return f"sent SIGTERM to {pid}"
    except Exception as exc:  # noqa: BLE001
        return f"STOP written; signal failed: {exc}"
