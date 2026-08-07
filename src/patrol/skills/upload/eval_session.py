#!/usr/bin/env python3
"""Evaluate a CRUP/upload session and write result_summary.json.

Usage:
  python -m patrol.skills.upload.eval_session records/<session_id>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _upload_cfg(session: dict[str, Any]) -> dict[str, Any]:
    for key in ("spec", "draft_spec"):
        block = session.get(key) or {}
        if isinstance(block, dict) and isinstance(block.get("upload"), dict):
            return dict(block["upload"])
    for ref in session.get("skills") or []:
        if ref.get("name") == "upload":
            return dict(ref.get("config") or {})
    return {}


def evaluate(session_dir: Path) -> dict[str, Any]:
    session_path = session_dir / "session.json"
    if not session_path.exists():
        raise SystemExit(f"missing {session_path}")
    session = json.loads(session_path.read_text(encoding="utf-8"))
    cfg = _upload_cfg(session)
    stats = dict(cfg.get("stats") or {})
    rows = [r for r in _load_jsonl(session_dir / "action_log.jsonl") if r.get("skill") == "upload"]

    file_size = int(cfg.get("file_size") or 0)
    retransmit = int(stats.get("retransmit_bytes") or 0)
    phase = cfg.get("phase")
    delivery_success = phase == "done" or cfg.get("last_status") == "ok"

    ack_hist = [int(h.get("acked_bytes") or 0) for h in (stats.get("ack_history") or [])]
    ack_monotonic = all(ack_hist[i] <= ack_hist[i + 1] for i in range(len(ack_hist) - 1))

    schedule = session.get("schedule") or {}
    adjust = schedule.get("adjust_log") or []
    schedule_adapted = any("upload_failed" in str(a.get("reason") or "") for a in adjust)

    started = stats.get("started_at")
    finished = stats.get("finished_at")
    wall = None
    goodput = None
    if started and finished and finished > started and file_size > 0:
        wall = float(finished) - float(started)
        goodput = file_size / wall if wall > 0 else None

    ticks_to_done = int(stats.get("ticks") or 0) if delivery_success else None
    integrity_ok = False
    if delivery_success:
        verifies = [r for r in rows if r.get("action") == "verify"]
        if verifies:
            integrity_ok = bool(verifies[-1].get("ok"))
        elif cfg.get("file_sha256"):
            integrity_ok = True
        else:
            integrity_ok = any(
                r.get("action") == "upload_once" and r.get("ok") for r in rows
            )

    retransmit_ratio = (retransmit / file_size) if file_size > 0 else None

    summary = {
        "session_dir": str(session_dir),
        "mode": cfg.get("mode"),
        "phase": phase,
        "src": cfg.get("src"),
        "dest": cfg.get("dest"),
        "file_size": file_size,
        "file_sha256": cfg.get("file_sha256"),
        "acked_bytes": cfg.get("acked_bytes"),
        "integrity_ok": integrity_ok,
        "delivery_success": delivery_success,
        "retransmit_bytes": retransmit,
        "retransmit_ratio": retransmit_ratio,
        "goodput_bps": goodput,
        "wall_time_sec": wall,
        "ticks_to_done": ticks_to_done,
        "schedule_adapted": schedule_adapted,
        "ack_monotonic": ack_monotonic if ack_hist else True,
        "chunks_ok": stats.get("chunks_ok"),
        "chunks_fail": stats.get("chunks_fail"),
        "upload_actions": len(rows),
        "thresholds": {
            "integrity_ok": True,
            "delivery_success": True,
            "ack_monotonic": True,
            "retransmit_ratio_lt_1": True,
        },
        "pass": bool(
            integrity_ok
            and delivery_success
            and (ack_monotonic if ack_hist else True)
            and (retransmit_ratio is None or retransmit_ratio < 1.0)
        ),
    }
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "session",
        type=Path,
        help="records/<session_id> directory or session id under records/",
    )
    ap.add_argument(
        "--records-root",
        type=Path,
        default=None,
        help="patrol root containing records/",
    )
    ap.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="default: <session>/result_summary.json",
    )
    args = ap.parse_args(argv)

    session_dir = args.session
    if not session_dir.is_dir():
        root = args.records_root or Path.cwd()
        candidate = root / "records" / str(args.session)
        if candidate.is_dir():
            session_dir = candidate
        else:
            raise SystemExit(f"session dir not found: {args.session}")

    summary = evaluate(session_dir)
    out = args.output or (session_dir / "result_summary.json")
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nWrote {out}", file=sys.stderr)
    return 0 if summary.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
