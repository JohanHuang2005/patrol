"""Environment helpers for PATROL_* variables."""

from __future__ import annotations

import os
from typing import Optional


def env_get(name: str, default: Optional[str] = None) -> Optional[str]:
    """Read an environment variable (typically ``PATROL_*``)."""
    val = os.environ.get(name)
    if val is not None:
        return val
    return default


def env_get_str(name: str, default: str = "") -> str:
    raw = env_get(name, None)
    if raw is None:
        return default
    return str(raw)


def env_truthy(name: str, default: str = "0") -> bool:
    return env_get_str(name, default).strip().lower() in ("1", "true", "yes", "on")
