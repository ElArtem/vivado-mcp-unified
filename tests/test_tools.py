"""MCP tool layer: envelope format, error mapping, run_tcl guards."""

from __future__ import annotations

import json

import pytest
from mcp.server.fastmcp import FastMCP

from vivado_mcp_unified import __version__, config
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


async def test_get_version_current_plugin(fake_vmcp, mcp_with_session):
    bundled_crc = config.tcl_fingerprint(config.bundled_tcl_dir())
    fake_vmcp.handlers["get_version"] = {
        "plugin_version": "0.1.0", "loaded_crc": bundled_crc,
        "vivado_version": "fake-2025.2",
    }
    resp = await _call(mcp_with_session, "get_version", {})
    assert resp["ok"] is True
    assert resp["data"]["server"]["version"] == __version__
    assert resp["data"]["server"]["bundled_tcl_crc"] == bundled_crc
    assert resp["data"]["loaded_plugin"]["crc_matches_bundled"] is True


async def test_get_version_stale_plugin(fake_vmcp, mcp_with_session):
    fake_vmcp.handlers["get_version"] = {
        "plugin_version": "0.0.9", "loaded_crc": "deadbeef",
    }
    resp = await _call(mcp_with_session, "get_version", {})
    assert resp["ok"] is True
    assert resp["data"]["loaded_plugin"]["crc_matches_bundled"] is False
    assert "reload_plugin" in resp["hint"]


async def test_get_version_plugin_without_handler(mcp_with_session):
    # Fake server answers UNKNOWN_COMMAND for unregistered commands —
    # exactly what an old plugin without get_version does.
    resp = await _call(mcp_with_session, "get_version", {})
    assert resp["ok"] is True
    assert resp["data"]["loaded_plugin"]["error"] == "UNKNOWN_COMMAND"
    assert "install" in resp["hint"]


async def test_get_version_without_session(fake_vmcp):
    mcp = FastMCP("test")
    session_tools.register(mcp, SessionManager())
    resp = await _call(mcp, "get_version", {})
    assert resp["ok"] is True
    assert resp["data"]["loaded_plugin"] is None
    assert resp["data"]["server"]["bundled_tcl_crc"]


async def test_no_session_gives_actionable_error(fake_vmcp):
    mcp = FastMCP("test")
    session_tools.register(mcp, SessionManager())
    resp = await _call(mcp, "run_tcl", {"tcl": "puts hi"})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "SESSION"
    assert "start_session" in resp["error"]["message"]
