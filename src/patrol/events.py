"""Session journal (journal.jsonl) — incremental lifecycle / trial / progress / think.

In ``records_mode=normal``, journal writes are skipped (engine keeps session.json /
runtime.json). Full journal is written only in ``debug`` mode.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from patrol.records_mode import is_debug_mode
from patrol.timefmt import format_cst, format_iso_cst

# Written even in normal mode (small operational audit for explore / config).
ALWAYS_JOURNAL_KINDS = frozenset({"trial", "spec_revise"})

# Debug-mode whitelist of journal kinds (includes always-kinds).
JOURNAL_KINDS = frozenset(
    {
        "lifecycle",
        "spec_revise",
        "trial",
        "run_progress",
        "think",
    }
)


def journal_path(session_dir: Path) -> Path:
    return session_dir / "journal.jsonl"


# Backward-compatible alias used by older call sites / docs strings
events_path = journal_path


def session_records_mode(session_dir: Path) -> str:
    """Read pinned records_mode from session.json (default normal)."""
    path = session_dir / "session.json"
    if not path.is_file():
        return "normal"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "normal"
    if isinstance(data, dict):
        mode = data.get("records_mode")
        if not mode and isinstance(data.get("meta"), dict):
            mode = data["meta"].get("records_mode")
        if mode:
            return str(mode).strip().lower() or "normal"
    return "normal"


def journal_enabled(session_dir: Path, *, kind: str | None = None) -> bool:
    """Fat journal kinds are debug-only; trial/spec_revise always allowed."""
    if kind in ALWAYS_JOURNAL_KINDS:
        return True
    return is_debug_mode(session_records_mode(session_dir))


def append_event(
    session_dir: Path,
    *,
    kind: str,
    payload: dict[str, Any] | None = None,
    ts: float | None = None,
) -> None:
    """Append one journal event. Verbose kinds no-op in normal records_mode."""
    if not journal_enabled(session_dir, kind=kind):
        return
    ts = float(ts if ts is not None else time.time())
    row: dict[str, Any] = {
        "ts": ts,
        "ts_cst": format_cst(ts),
        "ts_iso": format_iso_cst(ts),
        "kind": kind,
        **(payload or {}),
    }
    path = journal_path(session_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def append_journal(
    session_dir: Path,
    *,
    kind: str,
    payload: dict[str, Any] | None = None,
    ts: float | None = None,
) -> None:
    if kind not in JOURNAL_KINDS:
        raise ValueError(f"journal kind not allowed: {kind!r}; expected one of {sorted(JOURNAL_KINDS)}")
    append_event(session_dir, kind=kind, payload=payload, ts=ts)


def count_events(session_dir: Path) -> int:
    path = journal_path(session_dir)
    if not path.exists():
        return 0
    return sum(1 for _ in path.open(encoding="utf-8"))


def iter_journal(session_dir: Path, *, kinds: set[str] | None = None):
    path = journal_path(session_dir)
    if not path.exists():
        return
    for line in path.open(encoding="utf-8"):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if kinds is not None and row.get("kind") not in kinds:
            continue
        yield row
