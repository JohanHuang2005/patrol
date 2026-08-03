"""Beijing time (Asia/Shanghai) formatting for user-visible timestamps."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

CST = ZoneInfo("Asia/Shanghai")


def now_ts() -> float:
    import time

    return time.time()


def to_cst(ts: float | None = None) -> datetime:
    import time

    if ts is None:
        ts = time.time()
    return datetime.fromtimestamp(float(ts), tz=CST)


def format_cst(ts: float | None = None) -> str:
    """Human-readable: YYYY-MM-DD HH:mm:ss CST"""
    return to_cst(ts).strftime("%Y-%m-%d %H:%M:%S CST")


def format_iso_cst(ts: float | None = None) -> str:
    """ISO-like with +08:00 offset."""
    return to_cst(ts).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def stamp_pair(ts: float | None = None) -> dict[str, Any]:
    """unix + Beijing labels for persistence / export."""
    import time

    if ts is None:
        ts = time.time()
    ts = float(ts)
    return {
        "unix": ts,
        "cst": format_cst(ts),
        "iso": format_iso_cst(ts),
    }
