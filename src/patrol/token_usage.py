"""Track Pi patrol token usage into session records."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from patrol.queue import append_jsonl
from patrol.session import SessionStore


def snapshot_session_files(sessions_dir: Path) -> dict[str, float]:
    if not sessions_dir.is_dir():
        return {}
    return {str(p.resolve()): p.stat().st_mtime for p in sessions_dir.glob("*.jsonl")}


def _parse_session_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return rows
    for line in lines:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") != "message":
            continue
        msg = obj.get("message") or {}
        if msg.get("role") != "assistant":
            continue
        usage = msg.get("usage") or {}
        total = int(usage.get("totalTokens") or 0)
        if total <= 0 and not usage.get("input"):
            continue
        rows.append(
            {
                "ts": obj.get("timestamp"),
                "model": msg.get("model") or "unknown",
                "provider": msg.get("provider") or "unknown",
                "input": int(usage.get("input") or 0),
                "output": int(usage.get("output") or 0),
                "cache_read": int(usage.get("cacheRead") or 0),
                "cache_write": int(usage.get("cacheWrite") or 0),
                "total": total or int(usage.get("input") or 0) + int(usage.get("output") or 0),
                "session_file": str(path),
            }
        )
    return rows


def collect_new_session_usage(
    patrol_root: Path,
    before: dict[str, float],
    *,
    store: SessionStore | None = None,
) -> list[dict[str, Any]]:
    sessions_dir = patrol_root / "records" / "sessions"
    after = snapshot_session_files(sessions_dir)
    out: list[dict[str, Any]] = []
    for path_str, mtime in after.items():
        if before.get(path_str, 0) >= mtime:
            continue
        path = Path(path_str)
        if store is not None and not _session_jsonl_matches_store(path, store):
            continue
        out.extend(_parse_session_jsonl(path))
    return out


def _load_existing_paths(jsonl_path: Path) -> set[str]:
    seen: set[str] = set()
    if not jsonl_path.exists():
        return seen
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = row.get("dedupe_key")
        if key:
            seen.add(str(key))
    return seen


def _token_paths(store: SessionStore) -> tuple[Path, Path]:
    base = store.ensure_subdir("debug") if store.is_debug else store.dir
    return base / "token_usage.jsonl", base / "token_usage_summary.json"


def record_patrol_usage(
    store: SessionStore,
    usage_rows: list[dict[str, Any]],
    *,
    patrol_ts: float | None = None,
) -> dict[str, Any]:
    """Append new usage rows and refresh token_usage_summary.json (debug only)."""
    if not store.is_debug:
        return {"new_api_calls": 0, "patrol_total": 0, "campaign_total": 0, "skipped": "normal_mode"}
    patrol_ts = patrol_ts or time.time()
    jsonl_path, summary_path = _token_paths(store)
    seen = _load_existing_paths(jsonl_path)

    patrol_totals = {"input": 0, "output": 0, "total": 0, "api_calls": 0}
    new_rows = 0
    for row in usage_rows:
        dedupe_key = f"{row.get('session_file')}:{row.get('ts')}:{row.get('total')}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        new_rows += 1
        entry = {
            **row,
            "patrol_ts": patrol_ts,
            "session_id": store.session_id,
            "dedupe_key": dedupe_key,
        }
        append_jsonl(jsonl_path, entry)
        patrol_totals["input"] += int(row.get("input") or 0)
        patrol_totals["output"] += int(row.get("output") or 0)
        patrol_totals["total"] += int(row.get("total") or 0)
        patrol_totals["api_calls"] += 1

    summary = _rebuild_summary(jsonl_path)
    summary["last_patrol"] = {
        **patrol_totals,
        "ts": patrol_ts,
        "ts_human": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(patrol_ts)),
        "new_api_calls": new_rows,
    }
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "new_api_calls": new_rows,
        "patrol_total": patrol_totals["total"],
        "campaign_total": summary.get("totals", {}).get("total", 0),
    }


def ingest_patrol_sessions(
    store: SessionStore,
    before: dict[str, float],
    *,
    patrol_ts: float | None = None,
) -> dict[str, Any]:
    rows = collect_new_session_usage(store.root, before, store=store)
    return record_patrol_usage(store, rows, patrol_ts=patrol_ts)


def _session_jsonl_matches_store(path: Path, store: SessionStore) -> bool:
    """Heuristic: Pi patrol sessions usually mention the patrol session id or records dir."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    needles = (store.session_id, str(store.dir), f"records/{store.session_id}")
    return any(n in text for n in needles)


def sync_session_token_usage(store: SessionStore) -> dict[str, Any]:
    """Backfill token usage from Pi session jsonl files tied to this patrol session."""
    sessions_dir = store.root / "records" / "sessions"
    rows: list[dict[str, Any]] = []
    matched_files = 0
    for path in sorted(sessions_dir.glob("*.jsonl")):
        if not _session_jsonl_matches_store(path, store):
            continue
        matched_files += 1
        rows.extend(_parse_session_jsonl(path))
    result = record_patrol_usage(store, rows, patrol_ts=time.time())
    result["matched_session_files"] = matched_files
    return result


def _rebuild_summary(jsonl_path: Path) -> dict[str, Any]:
    totals = {"input": 0, "output": 0, "total": 0, "api_calls": 0, "patrols": 0}
    by_model: dict[str, dict[str, int]] = {}
    patrol_ts_set: set[float] = set()

    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            inp = int(row.get("input") or 0)
            out = int(row.get("output") or 0)
            tot = int(row.get("total") or inp + out)
            totals["input"] += inp
            totals["output"] += out
            totals["total"] += tot
            totals["api_calls"] += 1
            if row.get("patrol_ts") is not None:
                patrol_ts_set.add(float(row["patrol_ts"]))
            model = str(row.get("model") or "unknown")
            bucket = by_model.setdefault(model, {"input": 0, "output": 0, "total": 0, "api_calls": 0})
            bucket["input"] += inp
            bucket["output"] += out
            bucket["total"] += tot
            bucket["api_calls"] += 1

    totals["patrols"] = len(patrol_ts_set)
    return {
        "updated_at": time.time(),
        "totals": totals,
        "by_model": by_model,
    }


def ensure_token_usage_summary(store: SessionStore) -> Path:
    """Write token_usage_summary.json in debug mode (no-op path in normal)."""
    if not store.is_debug:
        return store.dir / "journal.jsonl"
    jsonl_path, summary_path = _token_paths(store)
    summary = _rebuild_summary(jsonl_path)
    summary["session_id"] = store.session_id
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary_path
