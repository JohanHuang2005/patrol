"""Full transcript logging — no truncation of stored content."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from aea.session import SessionStore


def append_event(
    store: SessionStore,
    *,
    role: str,
    content: str,
    event_type: str = "message",
    meta: dict[str, Any] | None = None,
) -> None:
    blob_ref = None
    body = content
    # Externalize very large payloads but keep them complete on disk
    if len(content) > 200_000:
        blob_name = f"{int(time.time() * 1000)}_{event_type}_{role}.txt"
        blob_path = store.dir / "transcript_blobs" / blob_name
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        blob_path.write_text(content, encoding="utf-8")
        blob_ref = str(blob_path)
        body = content[:2000] + f"\n\n[full content -> {blob_ref}]"

    row: dict[str, Any] = {
        "ts": time.time(),
        "role": role,
        "type": event_type,
        "content": body,
    }
    if meta:
        row["meta"] = meta
    if blob_ref:
        row["blob"] = blob_ref
    store.append_jsonl(store.transcript_path, row)


def archive_text(store: SessionStore, name: str, content: str) -> Path:
    """Write a full side artifact (e.g. Pi session dump) without truncation."""
    path = store.dir / "think" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    append_event(
        store,
        role="system",
        content=f"archived {name} ({len(content)} chars)",
        event_type="archive",
        meta={"path": str(path), "bytes": len(content.encode('utf-8'))},
    )
    return path
