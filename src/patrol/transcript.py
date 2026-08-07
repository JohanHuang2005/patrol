"""Lifecycle / think logging → journal.jsonl (debug may archive full text)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from patrol.events import append_journal
from patrol.session import SessionStore


# event_type → journal kind
_LIFECYCLE_TYPES = frozenset(
    {
        "plan_start",
        "plan_draft",
        "plan_revise",
        "plan_approve",
        "plan_approve_warnings",
        "message",
        "pi_timeout",
        "pi_error",
        "pi_done",
        "schedule",
        "archive",
    }
)


def append_event(
    store: SessionStore,
    *,
    role: str,
    content: str,
    event_type: str = "message",
    meta: dict[str, Any] | None = None,
) -> None:
    meta = meta or {}
    summary = content if len(content) <= 500 else content[:500] + "…"

    if event_type == "briefing":
        append_journal(
            store.dir,
            kind="think",
            payload={
                "role": role,
                "summary": summary,
                "wakeups": meta.get("wakeups"),
                "bytes": meta.get("bytes"),
            },
        )
        return

    if event_type in _LIFECYCLE_TYPES or True:
        append_journal(
            store.dir,
            kind="lifecycle",
            payload={
                "role": role,
                "type": event_type,
                "summary": summary,
                "meta": {k: meta[k] for k in list(meta)[:12]} if meta else {},
            },
        )

    if store.is_debug and len(content) > 2000:
        blob_name = f"{int(time.time() * 1000)}_{event_type}_{role}.txt"
        blob_path = store.ensure_subdir("debug") / "transcript_blobs" / blob_name
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        blob_path.write_text(content, encoding="utf-8")


def archive_text(store: SessionStore, name: str, content: str) -> Path:
    """Write a full side artifact only in debug mode; always journal a short think/lifecycle note."""
    if store.is_debug:
        path = store.ensure_subdir("debug") / "think" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        append_event(
            store,
            role="system",
            content=f"archived {name} ({len(content)} chars)",
            event_type="archive",
            meta={"path": str(path), "bytes": len(content.encode("utf-8"))},
        )
        return path
    append_journal(
        store.dir,
        kind="think",
        payload={
            "role": "system",
            "summary": f"archived {name} ({len(content)} chars) [not persisted in normal mode]",
            "name": name,
            "bytes": len(content.encode("utf-8")),
        },
    )
    return store.journal_path
