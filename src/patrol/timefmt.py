"""User-visible timestamp formatting (timezone via PATROL_TZ, default Asia/Shanghai)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from patrol.env import env_get_str


def _tz() -> ZoneInfo:
    name = env_get_str("PATROL_TZ", "Asia/Shanghai")
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo("Asia/Shanghai")


def now_ts() -> float:
    import time

    return time.time()


def to_cst(ts: float | None = None) -> datetime:
    """Localize unix ts to PATROL_TZ (historically named CST helper)."""
    import time

    if ts is None:
        ts = time.time()
    return datetime.fromtimestamp(float(ts), tz=_tz())


def format_cst(ts: float | None = None) -> str:
    """Human-readable: YYYY-MM-DD HH:mm:ss <tzname>"""
    dt = to_cst(ts)
    # Keep "CST" suffix when using default Asia/Shanghai for back-compat.
    label = "CST" if str(dt.tzinfo) == "Asia/Shanghai" else dt.tzname() or "TZ"
    return dt.strftime(f"%Y-%m-%d %H:%M:%S {label}")


def format_iso_cst(ts: float | None = None) -> str:
    """ISO-like with offset."""
    return to_cst(ts).isoformat(timespec="seconds")


def stamp_pair(ts: float | None = None) -> dict[str, Any]:
    """unix + localized labels for persistence / export."""
    import time

    if ts is None:
        ts = time.time()
    ts = float(ts)
    return {
        "unix": ts,
        "cst": format_cst(ts),
        "iso": format_iso_cst(ts),
    }
