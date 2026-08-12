"""Compact summaries for CLI / Pi tool outputs."""

from __future__ import annotations

from typing import Any


def summarize_plan(data: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
    if full:
        return data
    plan = data.get("plan") or {}
    meta = data.get("meta") or {}
    skills = []
    for ref in plan.get("skills") or []:
        cfg = ref.get("config") or {}
        skills.append(
            {
                "name": ref.get("name"),
                "project_root": cfg.get("project_root"),
                "whitelist": cfg.get("whitelist"),
                "gpus": cfg.get("gpus"),
            }
        )
    return {
        "session_id": data.get("session_id"),
        "dir": data.get("dir"),
        "status": meta.get("status"),
        "goal": plan.get("goal"),
        "success_criteria": plan.get("success_criteria"),
        "skills": skills,
        "schedule": plan.get("schedule"),
        "budgets": plan.get("budgets"),
        "agent": plan.get("agent"),
        "plan_md_path": data.get("plan_md") and "(use --full for plan_md text)",
        "hint": "Pass --full to plan get for complete JSON and plan_md body.",
    }


def summarize_tick(data: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
    if full:
        return data
    actions = data.get("actions") or []
    action_types = [a.get("type") or a.get("action") for a in actions]
    pi = data.get("pi") or {}
    return {
        "session_id": data.get("session_id"),
        "status": data.get("status"),
        "wakeups": data.get("wakeups"),
        "next_wake_at": data.get("next_wake_at"),
        "interval_sec": data.get("interval_sec"),
        "briefing_path": data.get("briefing_path"),
        "actions_count": len(actions),
        "action_types": action_types,
        "triggers": [t.get("name") for t in (data.get("triggers") or []) if isinstance(t, dict)],
        "pi_status": pi.get("status"),
        "pi_token_total": (pi.get("token_usage") or {}).get("total"),
        "hint": "Pass --full to run tick for complete action payloads.",
    }


def summarize_enqueue(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": data.get("ok"),
        "session": data.get("session"),
        "from_run": data.get("from_run"),
        "child_run_id": data.get("child_run_id"),
        "status": data.get("status"),
        "overrides": data.get("overrides"),
        "hint": data.get("hint"),
    }
