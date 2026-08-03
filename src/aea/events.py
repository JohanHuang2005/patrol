"""Unified session event log (events.jsonl) — ticks / decisions / transcript key events."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from aea.timefmt import format_cst, format_iso_cst


def events_path(session_dir: Path) -> Path:
    return session_dir / "events.jsonl"


def append_event(
    session_dir: Path,
    *,
    kind: str,
    payload: dict[str, Any] | None = None,
    ts: float | None = None,
) -> None:
    """Append one event. Kind examples: tick, decision, briefing, schedule, system."""
    ts = float(ts if ts is not None else time.time())
    row: dict[str, Any] = {
        "ts": ts,
        "ts_cst": format_cst(ts),
        "ts_iso": format_iso_cst(ts),
        "kind": kind,
        **(payload or {}),
    }
    path = events_path(session_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def count_events(session_dir: Path) -> int:
    path = events_path(session_dir)
    if not path.exists():
        return 0
    return sum(1 for _ in path.open(encoding="utf-8"))
