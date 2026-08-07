#!/usr/bin/env python3
"""Inject link failures during CRUP/scp by killing SSH transfer children.

Usage:
  python -m patrol.skills.upload.fault_inject --interval 15-45 --mode kill-ssh-child --duration 600
"""

from __future__ import annotations

import argparse
import os
import random
import signal
import subprocess
import sys
import time


def _pgrep(pattern: str, uid: int) -> list[tuple[int, str]]:
    try:
        out = subprocess.check_output(
            ["pgrep", "-u", str(uid), "-a", pattern],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        return []
    rows: list[tuple[int, str]] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        pid_s, _, cmd = line.partition(" ")
        if not pid_s.isdigit():
            continue
        rows.append((int(pid_s), cmd))
    return rows


def kill_ssh_children(*, kills: list[int]) -> int:
    """Kill this user's ssh/scp processes that look like CRUP writers or scp uploads."""
    hit = 0
    uid = os.getuid()
    for pid, cmd in _pgrep("ssh", uid):
        if " -R " in cmd or "fault_inject" in cmd:
            continue
        if (
            "import os,sys" in cmd
            or "os.lseek" in cmd
            or cmd.startswith("scp ")
            or "/scp " in cmd
        ):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                continue
            hit = 1
            kills[0] += 1
            print(f"[fault] {time.strftime('%Y-%m-%dT%H:%M:%S%z')} killed pid={pid} cmd={cmd[:120]}")
    for pid, cmd in _pgrep("^scp", uid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            continue
        hit = 1
        kills[0] += 1
        print(f"[fault] {time.strftime('%Y-%m-%dT%H:%M:%S%z')} killed scp pid={pid} cmd={cmd[:120]}")
    if hit == 0:
        print(f"[fault] {time.strftime('%Y-%m-%dT%H:%M:%S%z')} no matching transfer process")
    return hit


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--interval", default="15-45", help="MIN-MAX seconds between kills")
    ap.add_argument("--mode", default="kill-ssh-child", choices=["kill-ssh-child"])
    ap.add_argument("--duration", type=int, default=0, help="0 = run until Ctrl-C")
    args = ap.parse_args(argv)

    try:
        min_i_s, max_i_s = args.interval.split("-", 1)
        min_i, max_i = int(min_i_s), int(max_i_s)
    except ValueError as exc:
        raise SystemExit("bad --interval (want MIN-MAX)") from exc

    start = time.time()
    kills = [0]
    print(
        f"[fault] mode={args.mode} interval={min_i}-{max_i}s "
        f"duration={args.duration or 'forever'} uid={os.getuid()}"
    )
    while True:
        if args.duration > 0 and (time.time() - start) >= args.duration:
            print(f"[fault] duration reached, exiting (kills={kills[0]})")
            return 0
        time.sleep(min_i + random.randint(0, max(0, max_i - min_i)))
        if args.mode == "kill-ssh-child":
            kill_ssh_children(kills=kills)
        else:
            print(f"unknown mode: {args.mode}", file=sys.stderr)
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
