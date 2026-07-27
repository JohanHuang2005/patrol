"""Minimal MCP stdio server exposing AEA session/plan/run tools.

Requires optional dependency: pip install mcp
Run: python -m aea.mcp_server
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _root() -> Path:
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "scripts" / "aea.sh").is_file():
            return p
    return here.parents[3]


def main() -> int:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        print(
            "mcp package not installed. Install with: pip install mcp\n"
            "Or use Pi chat + `aea` CLI without MCP.",
            file=sys.stderr,
        )
        return 1

    from aea.plan import plan_approve, plan_get, plan_revise, plan_start
    from aea.report_final import generate_report
    from aea.runtime import run_session_tick, stop_session_daemon
    from aea.schedule import set_interval
    from aea.session import SessionStore
    from aea.skills import list_skills

    mcp = FastMCP("aea")
    root = _root()

    @mcp.tool()
    def aea_skills() -> str:
        """List available AEA skills."""
        return json.dumps([s.__dict__ for s in list_skills()], ensure_ascii=False, indent=2)

    @mcp.tool()
    def aea_plan_start(text: str, skill: str = "", project_root: str = "") -> str:
        """Draft a plan from natural language. Returns session id + plan."""
        skills = [skill] if skill.strip() else None
        store = plan_start(
            root,
            text,
            skills=skills,
            project_root=project_root or None,
        )
        return json.dumps(plan_get(store), ensure_ascii=False, indent=2)

    @mcp.tool()
    def aea_plan_revise(session: str, text: str, skill: str = "") -> str:
        """Revise a draft plan with more natural language."""
        store = SessionStore.open(root, session)
        skills = [skill] if skill.strip() else None
        plan_revise(store, text, skills=skills)
        return json.dumps(plan_get(store), ensure_ascii=False, indent=2)

    @mcp.tool()
    def aea_plan_get(session: str) -> str:
        """Get current plan and meta for a session."""
        store = SessionStore.open(root, session)
        return json.dumps(plan_get(store), ensure_ascii=False, indent=2)

    @mcp.tool()
    def aea_plan_approve(session: str) -> str:
        """Approve the current plan so it can be run."""
        store = SessionStore.open(root, session)
        plan_approve(store)
        return f"approved {session}"

    @mcp.tool()
    def aea_run_tick(session: str, pi: bool = False) -> str:
        """Run one scheduled wakeup tick (skill on_tick; optional Pi)."""
        store = SessionStore.open(root, session)
        return json.dumps(run_session_tick(store, invoke_pi=pi), ensure_ascii=False, indent=2)

    @mcp.tool()
    def aea_run_stop(session: str) -> str:
        """Stop a running session daemon."""
        store = SessionStore.open(root, session)
        return stop_session_daemon(store)

    @mcp.tool()
    def aea_schedule_set(session: str, interval_sec: int, reason: str = "manual") -> str:
        """Set session wake interval."""
        store = SessionStore.open(root, session)
        sch = set_interval(store, interval_sec, reason=reason)
        return json.dumps(sch.to_dict(), ensure_ascii=False, indent=2)

    @mcp.tool()
    def aea_report(session: str) -> str:
        """Generate final report.md/txt (and canvas if available)."""
        store = SessionStore.open(root, session)
        return json.dumps(generate_report(store), ensure_ascii=False, indent=2)

    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
