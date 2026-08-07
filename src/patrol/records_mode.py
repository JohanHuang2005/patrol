"""Session-pinned records mode (normal | debug). Replaces PATROL_VERBOSE_RECORDS."""

from __future__ import annotations

import os

from patrol.env import env_get
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from patrol.session import SessionStore

NORMAL = "normal"
DEBUG = "debug"
VALID = frozenset({NORMAL, DEBUG})


def resolve_create_mode(explicit: str | None = None) -> str:
    """Mode to pin when creating a session."""
    if explicit is not None and str(explicit).strip():
        mode = str(explicit).strip().lower()
        if mode in ("1", "true", "yes", "on", "verbose"):
            return DEBUG
        if mode in VALID:
            return mode
        raise ValueError(f"invalid records_mode={explicit!r}; use normal|debug")
    env = str(env_get("PATROL_RECORDS_MODE", "")).strip().lower()
    if env in VALID:
        return env
    if env in ("1", "true", "yes", "on", "verbose"):
        return DEBUG
    # Legacy env — only consulted at create time
    legacy = str(env_get("PATROL_VERBOSE_RECORDS", "0")).strip().lower()
    if legacy in ("1", "true", "yes", "on"):
        return DEBUG
    return NORMAL


def is_debug_mode(mode: str | None) -> bool:
    return str(mode or NORMAL).strip().lower() == DEBUG


def session_is_debug(store: SessionStore) -> bool:
    return is_debug_mode(store.records_mode)
