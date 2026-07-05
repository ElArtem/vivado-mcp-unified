"""SessionManager: attach lifecycle against the fake plugin."""

from __future__ import annotations

import pytest

from vivado_mcp_unified.session.manager import SessionManager
from vivado_mcp_unified.session.session import SessionError


async def test_attach_lifecycle(fake_vmcp):
    manager = SessionManager()
    session = await manager.start_session(mode="attach", port=fake_vmcp.port)
    assert session.state == "ready"
    assert session.vivado_version == "fake-2025.2"
    assert manager.current_id == session.session_id

    # Default resolution: no session_id → current session
    assert manager.get() is session

    data = await session.send_command("run_tcl", {"expr": "current_project"})
    assert data["result"] == "echo:current_project"

    health = await session.health_check()
    assert health["ping"] == "ok"

    stopped = await manager.stop_session()
    assert stopped["stopped"] == session.session_id
    with pytest.raises(SessionError):
        manager.get()


async def test_attach_bad_port_fails_fast():
    manager = SessionManager()
    with pytest.raises(SessionError):
        await manager.start_session(mode="attach", port=1)
    assert (await manager.list_sessions(probe_external=False))["sessions"] == []


async def test_duplicate_session_id_rejected(fake_vmcp):
    manager = SessionManager()
    await manager.start_session(mode="attach", session_id="main", port=fake_vmcp.port)
    with pytest.raises(SessionError):
        await manager.start_session(mode="attach", session_id="main", port=fake_vmcp.port)
    await manager.shutdown()


async def test_get_unknown_session(fake_vmcp):
    manager = SessionManager()
    await manager.start_session(mode="attach", port=fake_vmcp.port)
    with pytest.raises(SessionError):
        manager.get("nope")
    await manager.shutdown()


async def test_invalid_mode_rejected():
    manager = SessionManager()
    with pytest.raises(SessionError):
        await manager.start_session(mode="teleport")  # type: ignore[arg-type]


async def test_list_sessions_reports_external(fake_vmcp):
    manager = SessionManager()
    listing = await manager.list_sessions(probe_external=False)
    assert listing["sessions"] == []
