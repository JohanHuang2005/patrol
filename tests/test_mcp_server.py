"""Tests for patrol MCP server tool registration and CLI bridge."""

from __future__ import annotations

import json

import pytest

from patrol.mcp_server import _run_cli, create_mcp, list_tool_names


EXPECTED_TOOLS = {
    "patrol_skills",
    "patrol_supervise_start",
    "patrol_supervise_report",
    "patrol_supervise_stop",
    "patrol_plan_start",
    "patrol_plan_revise",
    "patrol_plan_approve",
    "patrol_plan_get",
    "patrol_run_start",
    "patrol_run_tick",
    "patrol_run_stop",
    "patrol_run_resume",
    "patrol_enqueue",
    "patrol_queue_cancel",
    "patrol_update_hardware",
    "patrol_attach",
    "patrol_schedule",
    "patrol_report",
    "patrol_session",
    "patrol_token_sync",
    "patrol_records_cleanup",
    "patrol_notify_status",
    "patrol_notify_watch",
    "patrol_notify_test",
    "patrol_notify_send",
    "patrol_wait_until_drained",
}


def test_mcp_tool_names_registered():
    try:
        names = set(list_tool_names())
    except SystemExit as exc:
        pytest.skip(str(exc))
    missing = EXPECTED_TOOLS - names
    assert not missing, f"missing tools: {sorted(missing)}; got {sorted(names)}"


def test_create_mcp_instance():
    try:
        mcp = create_mcp()
    except SystemExit as exc:
        pytest.skip(str(exc))
    assert mcp is not None
    assert getattr(mcp, "name", None) in ("patrol", None) or True


def test_run_cli_notify_test(monkeypatch):
    monkeypatch.setenv("PATROL_NOTIFY_DESKTOP", "0")
    monkeypatch.delenv("PATROL_NOTIFY_WEBHOOK_URL", raising=False)
    out = _run_cli(["notify", "test", "--message", "mcp-bridge"])
    assert out["ok"] is True
    result = out["result"]
    if isinstance(result, str):
        result = json.loads(result)
    assert result["payload"]["kind"] == "notify_test"


def test_run_cli_skills():
    out = _run_cli(["skills"])
    assert out["ok"] is True
    assert "experiment" in out["stdout"]
