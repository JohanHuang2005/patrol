"""Parse Pi session JSONL for LLM token usage and write campaign summaries."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def _usage_from_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    usage = msg.get("usage")
    if not isinstance(usage, dict):
        return None
    return {
        "input": int(usage.get("input") or usage.get("prompt_tokens") or 0),
        "output": int(usage.get("output") or usage.get("completion_tokens") or 0),
        "cache_read": int(usage.get("cacheRead") or usage.get("cache_read") or 0),
        "cache_write": int(usage.get("cacheWrite") or usage.get("cache_write") or 0),
        "reasoning": int(usage.get("reasoning") or 0),
        "total": int(
            usage.get("totalTokens")
            or usage.get("total_tokens")
            or (
                int(usage.get("input") or 0)
                + int(usage.get("output") or 0)
                + int(usage.get("cacheRead") or 0)
                + int(usage.get("cacheWrite") or 0)
                + int(usage.get("reasoning") or 0)
            )
        ),
        "model": str(msg.get("model") or msg.get("responseModel") or ""),
        "response_model": str(msg.get("responseModel") or ""),
        "provider": str(msg.get("provider") or ""),
    }


def summarize_session_file(path: Path) -> dict[str, Any]:
    """Aggregate token usage from one Pi session JSONL."""
    totals = {
        "input": 0,
        "output": 0,
        "cache_read": 0,
        "cache_write": 0,
        "reasoning": 0,
        "total": 0,
        "api_calls": 0,
    }
    by_model: dict[str, dict[str, int]] = {}
    turns: list[dict[str, Any]] = []
    if not path.exists():
        return {"session": str(path), "ok": False, "reason": "missing", **totals, "by_model": {}, "turns": []}

    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") != "message":
            continue
        msg = row.get("message")
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        u = _usage_from_message(msg)
        if not u:
            continue
        totals["api_calls"] += 1
        for k in ("input", "output", "cache_read", "cache_write", "reasoning", "total"):
            totals[k] += int(u[k])
        mid = u["response_model"] or u["model"] or "unknown"
        slot = by_model.setdefault(
            mid, {"input": 0, "output": 0, "total": 0, "api_calls": 0}
        )
        slot["input"] += u["input"]
        slot["output"] += u["output"]
        slot["total"] += u["total"]
        slot["api_calls"] += 1
        turns.append(
            {
                "ts": row.get("timestamp"),
                "model": mid,
                "input": u["input"],
                "output": u["output"],
                "total": u["total"],
            }
        )

    return {
        "session": str(path),
        "ok": True,
        **totals,
        "by_model": by_model,
        "turns": turns,
    }


def newest_session(sessions_dir: Path) -> Path | None:
    if not sessions_dir.is_dir():
        return None
    files = sorted(sessions_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def record_patrol_tokens(
    *,
    report_dir: Path,
    campaign: str,
    session_path: Path | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write per-patrol usage to token_usage.jsonl and refresh token_usage_summary.json."""
    report_dir.mkdir(parents=True, exist_ok=True)
    sessions_dir = report_dir / "think" / "pi_sessions"
    path = session_path or newest_session(sessions_dir)
    summary = summarize_session_file(path) if path else {
        "ok": False,
        "reason": "no_session",
        "input": 0,
        "output": 0,
        "total": 0,
        "api_calls": 0,
        "by_model": {},
        "turns": [],
    }
    row = {
        "ts": time.time(),
        "ts_human": time.strftime("%Y-%m-%d %H:%M:%S"),
        "campaign": campaign,
        "event": "patrol",
        **summary,
        "meta": meta or {},
    }
    # Drop bulky turn list from jsonl to keep file small; keep counts.
    row_out = {k: v for k, v in row.items() if k != "turns"}
    usage_path = report_dir / "token_usage.jsonl"
    with usage_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row_out, ensure_ascii=False) + "\n")

    # Cumulative summary across all patrol rows
    totals = {
        "input": 0,
        "output": 0,
        "cache_read": 0,
        "cache_write": 0,
        "reasoning": 0,
        "total": 0,
        "api_calls": 0,
        "patrols": 0,
    }
    by_model: dict[str, dict[str, int]] = {}
    if usage_path.exists():
        for line in usage_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            totals["patrols"] += 1
            for k in ("input", "output", "cache_read", "cache_write", "reasoning", "total", "api_calls"):
                totals[k] += int(r.get(k) or 0)
            for mid, slot in (r.get("by_model") or {}).items():
                agg = by_model.setdefault(mid, {"input": 0, "output": 0, "total": 0, "api_calls": 0})
                for kk in ("input", "output", "total", "api_calls"):
                    agg[kk] += int(slot.get(kk) or 0)

    campaign_summary = {
        "campaign": campaign,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": "Local 8012 models only; costs recorded as 0 by gateway. Use token counts for optimization.",
        "totals": totals,
        "by_model": by_model,
        "last_patrol": row_out,
        "artifacts": {
            "token_usage_jsonl": str(usage_path),
        },
    }
    (report_dir / "token_usage_summary.json").write_text(
        json.dumps(campaign_summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return campaign_summary
