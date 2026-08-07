"""Environment helpers with PATROL_* primary and AEA_* legacy fallback."""

from __future__ import annotations

import os
from typing import Optional


def _legacy_aea_name(patrol_name: str) -> str | None:
    """Map PATROL_* (and PATROL_MODE) to the historical AEA_* name."""
    if patrol_name == "PATROL_MODE":
        return "AEA_PATROL"
    if patrol_name.startswith("PATROL_"):
        return "AEA_" + patrol_name[len("PATROL_") :]
    return None


def env_get(name: str, default: Optional[str] = None) -> Optional[str]:
    """Read ``PATROL_*`` first, then the equivalent ``AEA_*`` (compat).

    ``name`` should be the new PATROL_* key (or ``PATROL_MODE``).
    """
    val = os.environ.get(name)
    if val is not None:
        return val
    legacy = _legacy_aea_name(name)
    if legacy:
        val = os.environ.get(legacy)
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
