"""Record plan/skill/file changes for auditability."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from aea.session import SessionStore


def _verbose_records() -> bool:
    return str(os.environ.get("AEA_VERBOSE_RECORDS", "0")).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def record_change(
    store: SessionStore,
    *,
    kind: str,
    summary: str,
    payload: dict[str, Any] | None = None,
) -> Path:
    store.ensure()
    from aea.events import append_event

    # Always mirror into unified events.jsonl
    append_event(
        store.dir,
        kind="change",
        payload={"change_kind": kind, "summary": summary, "payload": payload or {}},
    )
    # Compact mode: skip per-tick change files; keep important kinds on disk.
    important = kind in ("whitelist_expand", "plan", "plan_approve", "file_snapshot")
    if not _verbose_records() and not important:
        return store.dir / "events.jsonl"

    ts = time.strftime("%Y%m%d-%H%M%S")
    changes_dir = store.dir / "changes"
    changes_dir.mkdir(parents=True, exist_ok=True)
    path = changes_dir / f"{ts}_{kind}.json"
    # avoid collisions
    if path.exists():
        path = changes_dir / f"{ts}_{kind}_{int(time.time() * 1000) % 1000}.json"
    data = {
        "ts": time.time(),
        "kind": kind,
        "summary": summary,
        "payload": payload or {},
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def record_file_snapshot(store: SessionStore, path: Path, *, note: str = "") -> Path | None:
    if not path.exists() or not path.is_file():
        return None
    dest_dir = store.dir / "changes" / "files"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{int(time.time())}_{path.name}"
    dest.write_bytes(path.read_bytes())
    record_change(
        store,
        kind="file_snapshot",
        summary=note or f"snapshot {path}",
        payload={"src": str(path), "dest": str(dest)},
    )
    return dest
