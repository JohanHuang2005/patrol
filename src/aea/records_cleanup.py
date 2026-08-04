"""Cleanup helpers for records/<session_id>/ — dry-run by default."""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class CleanupPlan:
    dry_run: bool = True
    remove_sessions: list[str] = field(default_factory=list)
    trim_files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "remove_sessions": list(self.remove_sessions),
            "trim_files": list(self.trim_files),
            "notes": list(self.notes),
        }


def _session_doc(session_dir: Path) -> dict[str, Any] | None:
    path = session_dir / "session.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def _meta_status(session_dir: Path) -> str | None:
    doc = _session_doc(session_dir)
    if doc is None:
        return None
    return str(doc.get("status") or "")


def _session_mtime(session_dir: Path) -> float:
    sess = session_dir / "session.json"
    if sess.exists():
        try:
            return sess.stat().st_mtime
        except OSError:
            pass
    try:
        return session_dir.stat().st_mtime
    except OSError:
        return 0.0


def _is_dry_run_session(session_dir: Path) -> bool:
    doc = _session_doc(session_dir)
    if doc is None:
        return False
    for source in (doc.get("spec"), doc.get("draft_spec"), None):
        if isinstance(source, dict):
            for cfg in source.values():
                if isinstance(cfg, dict) and cfg.get("dry_launch"):
                    return True
    for sk in doc.get("skills") or []:
        cfg = (sk or {}).get("config") or {}
        if cfg.get("dry_launch"):
            return True
    return False


def plan_cleanup(
    records_root: Path,
    *,
    dry_run: bool = True,
    max_age_days: float | None = 30.0,
    include_failed: bool = True,
    include_stopped: bool = True,
    include_dry: bool = True,
    trim_logs: bool = True,
    patrol_log_max_mb: float = 20.0,
    keep_think: int = 5,
) -> CleanupPlan:
    """Build a cleanup plan. Never marks `running` sessions for deletion."""
    plan = CleanupPlan(dry_run=dry_run)
    if not records_root.is_dir():
        plan.notes.append(f"records root missing: {records_root}")
        return plan

    now = time.time()
    max_age_sec = None if max_age_days is None else float(max_age_days) * 86400.0

    for session_dir in sorted(p for p in records_root.iterdir() if p.is_dir()):
        status = _meta_status(session_dir)
        if status is None:
            plan.notes.append(f"skip no session.json: {session_dir.name}")
            continue
        if status == "running":
            plan.notes.append(f"skip running: {session_dir.name}")
            if trim_logs:
                _plan_trim_session(
                    plan,
                    session_dir,
                    patrol_log_max_mb=patrol_log_max_mb,
                    keep_think=keep_think,
                    allow_delete_session=False,
                )
            continue

        age = now - _session_mtime(session_dir)
        stale = max_age_sec is not None and age >= max_age_sec
        failed = include_failed and status in ("stopped",) and _looks_failed(session_dir)
        stopped = include_stopped and status == "stopped" and stale
        dry = include_dry and _is_dry_run_session(session_dir) and (
            stale or status in ("stopped", "completed", "drafting")
        )

        if stale or failed or stopped or dry:
            if status in ("running",):
                continue
            reason = []
            if stale:
                reason.append(f"age>={max_age_days}d")
            if failed:
                reason.append("failed/stopped")
            if dry:
                reason.append("dry_launch")
            plan.remove_sessions.append(f"{session_dir.name} ({', '.join(reason) or status})")
        elif trim_logs:
            _plan_trim_session(
                plan,
                session_dir,
                patrol_log_max_mb=patrol_log_max_mb,
                keep_think=keep_think,
                allow_delete_session=False,
            )

    return plan


def _looks_failed(session_dir: Path) -> bool:
    doc = _session_doc(session_dir)
    if not doc:
        return False
    try:
        if int(doc.get("failures") or 0) > 0:
            return True
        if doc.get("stopped_reason") in ("max_failures",):
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _plan_trim_session(
    plan: CleanupPlan,
    session_dir: Path,
    *,
    patrol_log_max_mb: float,
    keep_think: int,
    allow_delete_session: bool,
) -> None:
    for patrol in (session_dir / "patrol.log", session_dir / "debug" / "patrol.log"):
        if patrol.exists():
            try:
                mb = patrol.stat().st_size / (1024 * 1024)
            except OSError:
                mb = 0
            if mb > patrol_log_max_mb:
                plan.trim_files.append(f"{patrol} ({mb:.1f}MB -> truncate)")

    for think in (session_dir / "think", session_dir / "debug" / "think"):
        if think.is_dir():
            files = sorted(
                think.glob("patrol_briefing_*.md"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for old in files[keep_think:]:
                plan.trim_files.append(str(old))

    for name in ("debug/ticks.jsonl", "debug/token_usage.jsonl"):
        p = session_dir / name
        if p.exists() and p.stat().st_size > 5 * 1024 * 1024:
            plan.trim_files.append(str(p))


def apply_cleanup(records_root: Path, plan: CleanupPlan) -> dict[str, Any]:
    """Execute cleanup plan. If dry_run, return plan only."""
    if plan.dry_run:
        return {"ok": True, "applied": False, **plan.to_dict()}

    removed: list[str] = []
    trimmed: list[str] = []
    for item in plan.remove_sessions:
        sid = item.split(" ", 1)[0]
        path = records_root / sid
        if path.is_dir() and _meta_status(path) != "running":
            shutil.rmtree(path, ignore_errors=True)
            removed.append(sid)

    for fpath in plan.trim_files:
        raw = fpath.split(" (", 1)[0]
        path = Path(raw)
        if not path.exists():
            continue
        if path.name == "patrol.log":
            try:
                data = path.read_bytes()
                path.write_bytes(data[-2 * 1024 * 1024 :])
                trimmed.append(str(path))
            except OSError:
                pass
        elif "patrol_briefing_" in path.name or path.suffix in (".json", ".jsonl"):
            try:
                path.unlink()
                trimmed.append(str(path))
            except OSError:
                pass

    return {
        "ok": True,
        "applied": True,
        "removed_sessions": removed,
        "trimmed": trimmed,
        "dry_run": False,
    }
