"""Record plan/skill changes into journal (debug may also keep files)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from patrol.events import append_journal
from patrol.session import SessionStore


def record_change(
    store: SessionStore,
    *,
    kind: str,
    summary: str,
    payload: dict[str, Any] | None = None,
) -> Path:
    store.ensure()
    payload = payload or {}

    # Map change kinds → journal kinds
    if kind in ("plan_approve", "plan_draft", "plan_revision", "plan"):
        jkind = "lifecycle"
    elif kind in ("whitelist_expand", "locked_fields_ignored", "hardware_update"):
        jkind = "spec_revise"
    elif kind == "tick":
        # Fat tick changes are dropped in normal mode (progress goes via run_progress).
        if not store.is_debug:
            return store.journal_path
        jkind = "lifecycle"
    else:
        jkind = "lifecycle"

    append_journal(
        store.dir,
        kind=jkind,
        payload={
            "change_kind": kind,
            "summary": summary,
            "payload": _slim_payload(kind, payload, debug=store.is_debug),
        },
    )

    if store.is_debug:
        ts = time.strftime("%Y%m%d-%H%M%S")
        changes_dir = store.ensure_subdir("debug") / "changes"
        changes_dir.mkdir(parents=True, exist_ok=True)
        path = changes_dir / f"{ts}_{kind}.json"
        if path.exists():
            path = changes_dir / f"{ts}_{kind}_{int(time.time() * 1000) % 1000}.json"
        data = {
            "ts": time.time(),
            "kind": kind,
            "summary": summary,
            "payload": payload,
        }
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path
    return store.journal_path


def _slim_payload(kind: str, payload: dict[str, Any], *, debug: bool) -> dict[str, Any]:
    if debug:
        return payload
    if kind == "whitelist_expand":
        return {
            "added": payload.get("added"),
            "whitelist": payload.get("whitelist"),
        }
    if kind == "locked_fields_ignored":
        return {
            "ignored": payload.get("ignored"),
            "status": payload.get("status"),
        }
    if kind == "hardware_update":
        return {
            "updates": payload.get("updates"),
            "after": payload.get("after"),
        }
    if kind in ("plan_approve", "plan_draft", "plan_revision", "plan"):
        # Keep metadata only — not full plan dump
        return {
            "version": (payload.get("version") if isinstance(payload, dict) else None),
            "skills": [
                s.get("name")
                for s in (payload.get("skills") or [])
                if isinstance(s, dict)
            ]
            if isinstance(payload, dict)
            else [],
        }
    return {k: payload[k] for k in list(payload)[:8]} if payload else {}


def record_file_snapshot(store: SessionStore, path: Path, *, note: str = "") -> Path | None:
    if not path.exists() or not path.is_file():
        return None
    if not store.is_debug:
        record_change(
            store,
            kind="file_snapshot",
            summary=note or f"snapshot {path}",
            payload={"src": str(path)},
        )
        return None
    dest_dir = store.ensure_subdir("debug") / "changes" / "files"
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
