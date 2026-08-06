"""Patrol filesystem boundary helpers (mirrors .pi/extensions/aea sandbox rules)."""

from __future__ import annotations

from pathlib import Path


def path_within_boundary(abs_path: Path | str, boundary: Path | str) -> bool:
    """Return True if abs_path is boundary or a descendant (no .. escape)."""
    path = Path(abs_path).resolve()
    root = Path(boundary).resolve()
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def is_forbidden_mentor_path(abs_path: Path | str) -> bool:
    """Mentor home / GTTworkspace must never be written by agents.

    Uses string-prefix matching so inaccessible mentor trees still deny
    (Path.resolve may fail or short-circuit without traverse ACL).
    """
    raw = str(abs_path)
    try:
        raw = str(Path(abs_path).expanduser().absolute())
    except OSError:
        pass
    norm = raw.rstrip("/") or raw
    return norm == "/home/wangwenxuan" or norm.startswith("/home/wangwenxuan/")


def assert_writable_path(abs_path: Path | str, boundary: Path | str | None) -> str | None:
    """Return a rejection reason, or None if the path is allowed for write checks."""
    if is_forbidden_mentor_path(abs_path):
        return "writes under /home/wangwenxuan/ are forbidden"
    if boundary is not None and not path_within_boundary(abs_path, boundary):
        return f"path outside AEA_PROJECT_ROOT ({boundary})"
    return None
