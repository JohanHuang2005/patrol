"""patrol MCP server — full CLI surface for Cursor / Codex.

Run (stdio): ``python -m patrol.mcp_server`` or ``patrol-mcp``.
Requires optional extra: ``pip install -e ".[mcp]"``.
"""

from __future__ import annotations

import io
import json
import logging
import sys
from contextlib import redirect_stderr, redirect_stdout
from typing import Any, Optional

# Stdio transport: never print protocol noise to stdout.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("patrol.mcp")


def _require_fastmcp():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(
            "patrol MCP requires the optional extra: pip install -e \".[mcp]\" "
            f"(import error: {exc})"
        ) from exc
    return FastMCP


def _run_cli(argv: list[str]) -> dict[str, Any]:
    from patrol.cli import main

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    code = 1
    with redirect_stdout(out_buf), redirect_stderr(err_buf):
        try:
            code = int(main(argv) or 0)
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        except Exception as exc:  # noqa: BLE001
            err_buf.write(f"{type(exc).__name__}: {exc}\n")
            code = 1
    stdout = out_buf.getvalue().strip()
    stderr = err_buf.getvalue().strip()
    parsed: Any = None
    if stdout.startswith("{") or stdout.startswith("["):
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            parsed = None
    return {
        "ok": code == 0,
        "code": code,
        "argv": argv,
        "stdout": stdout,
        "stderr": stderr,
        "result": parsed if parsed is not None else stdout,
    }


def _json_dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def create_mcp() -> Any:
    FastMCP = _require_fastmcp()
    mcp = FastMCP("patrol")

    @mcp.tool()
    def patrol_skills(skill_path: Optional[list[str]] = None) -> str:
        """List installed patrol skills (built-in + external)."""
        argv: list[str] = []
        for p in skill_path or []:
            argv.extend(["--skill-path", p])
        argv.append("skills")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_supervise_start(
        text: str,
        skill: Optional[list[str]] = None,
        skill_path: Optional[list[str]] = None,
        project_root: Optional[str] = None,
        workdir: Optional[str] = None,
        records_mode: Optional[str] = None,
        approve: bool = False,
        daemon: bool = False,
        no_pi: bool = False,
    ) -> str:
        """Outer start: draft plan (default) or approve+daemon after human review."""
        argv: list[str] = []
        for p in skill_path or []:
            argv.extend(["--skill-path", p])
        argv.extend(["supervise", "start", "--text", text])
        for s in skill or []:
            argv.extend(["--skill", s])
        if project_root:
            argv.extend(["--project-root", project_root])
        if workdir:
            argv.extend(["--workdir", workdir])
        if records_mode:
            argv.extend(["--records-mode", records_mode])
        if approve:
            argv.append("--approve")
        if daemon:
            argv.append("--daemon")
        if no_pi:
            argv.append("--no-pi")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_supervise_report(session: Optional[str] = None) -> str:
        """Outer report: generate report.md and preview."""
        argv = ["supervise", "report"]
        if session:
            argv.extend(["--session", session])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_supervise_stop(session: Optional[str] = None) -> str:
        """Outer stop: stop daemon (does not kill in-flight runs); starts drain notify watcher."""
        argv = ["supervise", "stop"]
        if session:
            argv.extend(["--session", session])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_plan_start(
        text: str,
        skill: Optional[list[str]] = None,
        skill_path: Optional[list[str]] = None,
        project_root: Optional[str] = None,
        workdir: Optional[str] = None,
        records_mode: Optional[str] = None,
    ) -> str:
        """Draft a plan from natural language."""
        argv: list[str] = []
        for p in skill_path or []:
            argv.extend(["--skill-path", p])
        argv.extend(["plan", "start", "--text", text])
        for s in skill or []:
            argv.extend(["--skill", s])
        if project_root:
            argv.extend(["--project-root", project_root])
        if workdir:
            argv.extend(["--workdir", workdir])
        if records_mode:
            argv.extend(["--records-mode", records_mode])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_plan_revise(session: str, text: str, skill: Optional[list[str]] = None) -> str:
        """Revise a draft plan before approve."""
        argv = ["plan", "revise", "--session", session, "--text", text]
        for s in skill or []:
            argv.extend(["--skill", s])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_plan_approve(session: str) -> str:
        """Approve plan and freeze reviewed configs."""
        return _json_dump(_run_cli(["plan", "approve", "--session", session]))

    @mcp.tool()
    def patrol_plan_get(session: str, full: bool = False) -> str:
        """Show plan / session summary."""
        argv = ["plan", "get", "--session", session]
        if full:
            argv.append("--full")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_run_start(session: str, foreground: bool = False, no_pi: bool = False) -> str:
        """Start session daemon (background by default)."""
        argv = ["run", "start", "--session", session]
        if foreground:
            argv.append("--foreground")
        if no_pi:
            argv.append("--no-pi")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_run_tick(session: str, pi: bool = False, full: bool = False) -> str:
        """Single wakeup tick. Do NOT poll with pi=true from outer agents."""
        argv = ["run", "tick", "--session", session]
        if pi:
            argv.append("--pi")
        if full:
            argv.append("--full")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_run_stop(session: str) -> str:
        """Stop session daemon; starts drain notify watcher by default."""
        return _json_dump(_run_cli(["run", "stop", "--session", session]))

    @mcp.tool()
    def patrol_run_resume(session: str, foreground: bool = False, no_pi: bool = False) -> str:
        """Resume a stopped or interrupted supervision daemon."""
        argv = ["run", "resume", "--session", session]
        if foreground:
            argv.append("--foreground")
        if no_pi:
            argv.append("--no-pi")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_enqueue(
        session: str,
        from_run: str,
        overrides: list[str],
        hypothesis: str = "",
    ) -> str:
        """Enqueue whitelist overrides from a parent run."""
        argv = ["enqueue", "--session", session, "--from-run", from_run]
        for ov in overrides:
            argv.extend(["--override", ov])
        if hypothesis:
            argv.extend(["--hypothesis", hypothesis])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_queue_cancel(
        session: str,
        run_id: str,
        reason: str = "cancelled_by_pi",
    ) -> str:
        """Cancel a queued run. Does not kill running or quiet jobs."""
        argv = ["queue-cancel", "--session", session, "--run-id", run_id]
        if reason:
            argv.extend(["--reason", reason])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_update_hardware(
        session: str,
        idle_min_free_mb: Optional[int] = None,
        launch_reserve_mb: Optional[int] = None,
        max_jobs_per_gpu: Optional[str] = None,
        idle_util_pct: Optional[int] = None,
        idle_mem_mb: Optional[int] = None,
        max_queue_depth: Optional[int] = None,
    ) -> str:
        """Update GPU packing knobs (post-approve; does not touch whitelist/seed/gpus)."""
        argv = ["update-hardware", "--session", session]
        if idle_min_free_mb is not None:
            argv.extend(["--idle-min-free-mb", str(idle_min_free_mb)])
        if launch_reserve_mb is not None:
            argv.extend(["--launch-reserve-mb", str(launch_reserve_mb)])
        if max_jobs_per_gpu is not None:
            argv.extend(["--max-jobs-per-gpu", str(max_jobs_per_gpu)])
        if idle_util_pct is not None:
            argv.extend(["--idle-util-pct", str(idle_util_pct)])
        if idle_mem_mb is not None:
            argv.extend(["--idle-mem-mb", str(idle_mem_mb)])
        if max_queue_depth is not None:
            argv.extend(["--max-queue-depth", str(max_queue_depth)])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_attach(
        session: str,
        run_dir: str,
        gpu: Optional[int] = None,
        label: Optional[str] = None,
    ) -> str:
        """Attach an existing run directory to a session."""
        argv = ["attach", "--session", session, "--run-dir", run_dir]
        if gpu is not None:
            argv.extend(["--gpu", str(gpu)])
        if label:
            argv.extend(["--label", label])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_schedule(
        session: str,
        interval_sec: int,
        reason: str = "manual",
        wake_now: bool = False,
    ) -> str:
        """Adjust session schedule interval."""
        argv = ["schedule", "--session", session, "--interval-sec", str(interval_sec), "--reason", reason]
        if wake_now:
            argv.append("--wake-now")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_report(session: str) -> str:
        """Generate final report.md (+ optional canvas)."""
        return _json_dump(_run_cli(["report", "--session", session]))

    @mcp.tool()
    def patrol_session(session: str) -> str:
        """Session status (plan get)."""
        return _json_dump(_run_cli(["session", "--session", session]))

    @mcp.tool()
    def patrol_token_sync(session: str) -> str:
        """Backfill token usage from Pi session logs."""
        return _json_dump(_run_cli(["token", "sync", "--session", session]))

    @mcp.tool()
    def patrol_records_cleanup(
        apply: bool = False,
        max_age_days: float = 30.0,
        no_failed: bool = False,
        no_stopped: bool = False,
        no_dry: bool = False,
        no_trim_logs: bool = False,
        patrol_log_max_mb: float = 20.0,
        keep_think: int = 5,
    ) -> str:
        """Clean old/failed/dry sessions (default dry-run)."""
        argv = ["records", "cleanup", "--max-age-days", str(max_age_days)]
        if apply:
            argv.append("--apply")
        if no_failed:
            argv.append("--no-failed")
        if no_stopped:
            argv.append("--no-stopped")
        if no_dry:
            argv.append("--no-dry")
        if no_trim_logs:
            argv.append("--no-trim-logs")
        argv.extend(["--patrol-log-max-mb", str(patrol_log_max_mb), "--keep-think", str(keep_think)])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_notify_status(session: Optional[str] = None, refresh: bool = False) -> str:
        """Show drain / notify state for a session."""
        argv = ["notify", "status"]
        if session:
            argv.extend(["--session", session])
        if refresh:
            argv.append("--refresh")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_notify_watch(
        session: Optional[str] = None,
        background: bool = True,
        poll_sec: Optional[float] = None,
        timeout_sec: Optional[float] = None,
        force: bool = False,
    ) -> str:
        """Watch until workloads drained then notify (background by default)."""
        argv = ["notify", "watch"]
        if session:
            argv.extend(["--session", session])
        if background:
            argv.append("--background")
        if poll_sec is not None:
            argv.extend(["--poll-sec", str(poll_sec)])
        if timeout_sec is not None:
            argv.extend(["--timeout-sec", str(timeout_sec)])
        if force:
            argv.append("--force")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_notify_test(session: Optional[str] = None, message: str = "") -> str:
        """Send an immediate test notification (webhook / desktop) to verify channels."""
        argv = ["notify", "test"]
        if session:
            argv.extend(["--session", session])
        if message:
            argv.extend(["--message", message])
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_notify_send(session: Optional[str] = None, force: bool = False, no_refresh: bool = False) -> str:
        """Notify if session workloads are already drained (idempotent)."""
        argv = ["notify", "send"]
        if session:
            argv.extend(["--session", session])
        if force:
            argv.append("--force")
        if no_refresh:
            argv.append("--no-refresh")
        return _json_dump(_run_cli(argv))

    @mcp.tool()
    def patrol_wait_until_drained(
        session: str,
        poll_sec: float = 5.0,
        timeout_sec: float = 3600.0,
        force: bool = False,
    ) -> str:
        """Block until stop+drain (or timeout), then notify. Prefer for mentor handoff in chat."""
        argv = [
            "notify",
            "watch",
            "--session",
            session,
            "--poll-sec",
            str(poll_sec),
            "--timeout-sec",
            str(timeout_sec),
        ]
        if force:
            argv.append("--force")
        return _json_dump(_run_cli(argv))

    return mcp


def list_tool_names() -> list[str]:
    """Tool names registered on the server (for tests without running stdio)."""
    mcp = create_mcp()
    # FastMCP stores tools in mcp._tool_manager._tools or similar across versions
    names: list[str] = []
    mgr = getattr(mcp, "_tool_manager", None) or getattr(mcp, "_tools", None)
    if mgr is not None:
        tools = getattr(mgr, "_tools", None)
        if isinstance(tools, dict):
            names = sorted(tools.keys())
        elif isinstance(mgr, dict):
            names = sorted(mgr.keys())
    if not names:
        # Fallback: introspect decorated functions on module create path
        for attr in dir(mcp):
            if attr.startswith("patrol_"):
                names.append(attr)
    return names


def main() -> None:
    mcp = create_mcp()
    log.info("starting patrol MCP (stdio)")
    mcp.run()


if __name__ == "__main__":
    main()
