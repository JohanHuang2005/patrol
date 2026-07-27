"""Record plan/skill/file changes for auditability."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from aea.session import SessionStore


def record_change(
    store: SessionStore,
    *,
    kind: str,
    summary: str,
    payload: dict[str, Any] | None = None,
) -> Path:
    store.ensure()
    ts = time.strftime("%Y%m%d-%H%M%S")
    path = store.dir / "changes" / f"{ts}_{kind}.json"
    # avoid collisions
    if path.exists():
        path = store.dir / "changes" / f"{ts}_{kind}_{int(time.time() * 1000) % 1000}.json"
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
