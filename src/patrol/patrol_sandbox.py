"""Patrol filesystem boundary helpers (mirrors .pi/extensions/patrol sandbox rules)."""

from __future__ import annotations

from pathlib import Path

from patrol.env import env_get


def path_within_boundary(abs_path: Path | str, boundary: Path | str) -> bool:
    """Return True if abs_path is boundary or a descendant (no .. escape)."""
    path = Path(abs_path).resolve()
    root = Path(boundary).resolve()
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def forbidden_write_prefixes() -> list[str]:
    """Absolute path prefixes that must never be written.

    Configured via ``PATROL_FORBIDDEN_WRITE_PREFIXES`` (comma-separated).
    Empty by default (no lab-specific hardcoding). Legacy ``AEA_FORBIDDEN_WRITE_PREFIXES``
    is honored through ``env_get``.
    """
    raw = env_get("PATROL_FORBIDDEN_WRITE_PREFIXES", "") or ""
    out: list[str] = []
    for part in raw.split(","):
        p = part.strip()
        if not p:
            continue
        try:
            p = str(Path(p).expanduser().absolute())
        except OSError:
            pass
        out.append(p.rstrip("/") or p)
    return out


def is_forbidden_write_path(abs_path: Path | str) -> bool:
    """Return True if abs_path matches a configured forbidden write prefix."""
    raw = str(abs_path)
    try:
        raw = str(Path(abs_path).expanduser().absolute())
    except OSError:
        pass
    norm = raw.rstrip("/") or raw
    for prefix in forbidden_write_prefixes():
        if norm == prefix or norm.startswith(prefix + "/"):
            return True
    return False


# Back-compat alias used by older tests / call sites.
def is_forbidden_mentor_path(abs_path: Path | str) -> bool:
    return is_forbidden_write_path(abs_path)


def assert_writable_path(abs_path: Path | str, boundary: Path | str | None) -> str | None:
    """Return a rejection reason, or None if the path is allowed for write checks."""
    if is_forbidden_write_path(abs_path):
        return "writes under a PATROL_FORBIDDEN_WRITE_PREFIXES path are forbidden"
    if boundary is not None and not path_within_boundary(abs_path, boundary):
        return f"path outside PATROL_PROJECT_ROOT ({boundary})"
    return None
