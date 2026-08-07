"""Bounded run/experiment naming — prevents path growth on explore chains."""

from __future__ import annotations

import hashlib
import time

from patrol.campaign import LaunchBlock

# Linux filename limit is 255; keep run_dir basename well under that.
MAX_VARIANT_LEN = 12
MAX_BASENAME_LEN = 180


def explore_variant(overrides: list[str], *, salt: str | None = None) -> str:
    """Short variant token from whitelist overrides (never append to parent variant)."""
    parts = sorted(line.strip() for line in (overrides or []) if line.strip())
    payload = "|".join(parts) if parts else str(time.time_ns())
    if salt:
        payload = f"{payload}|{salt}"
    return f"x{hashlib.sha256(payload.encode()).hexdigest()[:8]}"


def queue_run_id(block: LaunchBlock) -> str:
    """Bounded patrol queue run_id (state key, not filesystem path)."""
    ts = int(time.time())
    var = _clip_variant(block.variant or "default")
    rid = f"q_{ts}_{block.slug}_{var}_s{block.seed}"
    return rid


def run_dir_basename(block: LaunchBlock, *, timestamp: str | None = None) -> str:
    """Filesystem run directory name under examples/<project>/runs/."""
    ts = timestamp or time.strftime("%Y%m%d-%H%M%S")
    var = _clip_variant(block.variant or "default")
    name = f"{block.slug}__{var}__s{block.seed}__t{ts}"
    if len(name) > MAX_BASENAME_LEN:
        short = hashlib.md5(name.encode()).hexdigest()[:8]
        name = f"{block.slug}__{short}__s{block.seed}__t{ts}"
    return name


def _clip_variant(variant: str) -> str:
    if len(variant) <= MAX_VARIANT_LEN:
        return variant
    return variant[:MAX_VARIANT_LEN]
