"""MCP tool layer: envelope format, error mapping, run_tcl guards."""

from __future__ import annotations

import json

import pytest
from mcp.server.fastmcp import FastMCP

from vivado_mcp_unified.session.manager import SessionManager
from vivado_mcp_unified.tools import session_tools


@pytest.fixture
async def mcp_with_session(fake_vmcp):
    mcp = FastMCP("test")
    manager = SessionManager()
    session_tools.register(mcp, manager)
    await manager.start_session(mode="attach", port=fake_vmcp.port)
    yield mcp
    await manager.shutdown()


async def _call(mcp: FastMCP, name: str, args: dict) -> dict:
    parts = await mcp.call_tool(name, args)
    # FastMCP returns a list of content parts; our tools emit one text part
    content = parts[0] if isinstance(parts, tuple) else parts
    text = content[0].text
    return json.loads(text)


async def test_run_tcl_ok(mcp_with_session):
    resp = await _call(mcp_with_session, "run_tcl", {"tcl": "version -short"})
    assert resp["ok"] is True
    assert resp["data"]["result"] == "echo:version -short"


async def test_run_tcl_remote_error_envelope(mcp_with_session):
    resp = await _call(mcp_with_session, "run_tcl", {"tcl": "boom"})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "TCL_ERROR"


async def test_run_tcl_refuses_exit(mcp_with_session):
    resp = await _call(mcp_with_session, "run_tcl", {"tcl": "  exit  "})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "REFUSED"


async def test_session_status_reports_health(mcp_with_session):
    resp = await _call(mcp_with_session, "session_status", {})
    assert resp["ok"] is True
    assert resp["data"]["health"]["ping"] == "ok"


async def test_no_session_gives_actionable_error(fake_vmcp):
    mcp = FastMCP("test")
    session_tools.register(mcp, SessionManager())
    resp = await _call(mcp, "run_tcl", {"tcl": "puts hi"})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "SESSION"
    assert "start_session" in resp["error"]["message"]
