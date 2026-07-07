"""Stage 2 tools: project / flow / reports / netlist wrappers over the plugin."""

from __future__ import annotations

import json

import pytest
from mcp.server.fastmcp import FastMCP

from vivado_mcp_unified.session.manager import SessionManager
from vivado_mcp_unified.tools import (
    flow_tools,
    netlist_tools,
    project_tools,
    report_tools,
    session_tools,
)


@pytest.fixture
async def env(fake_vmcp):
    mcp = FastMCP("test")
    manager = SessionManager()
    for mod in (session_tools, project_tools, flow_tools, report_tools, netlist_tools):
        mod.register(mcp, manager)
    session = await manager.start_session(mode="attach", port=fake_vmcp.port)
    yield mcp, manager, session, fake_vmcp
    await manager.shutdown()


async def _call(mcp: FastMCP, name: str, args: dict) -> dict:
    parts = await mcp.call_tool(name, args)
    content = parts[0] if isinstance(parts, tuple) else parts
    return json.loads(content[0].text)


async def test_open_project_passes_params_and_hints(env):
    mcp, _, _, fake = env
    fake.handlers["open_project"] = {
        "name": "demo", "part": "xc7a35t", "top": "top",
        "runs": [{"name": "synth_1", "status": "Not started", "progress": 0}],
    }
    resp = await _call(mcp, "open_project", {"path": "/x/demo.xpr", "force": True})
    assert resp["ok"] is True
    req = fake.received[-1]
    assert req["command"] == "open_project"
    assert req["params"] == {"path": "/x/demo.xpr", "read_only": False, "force": True}
    assert "run_synthesis" in resp["hint"]


async def test_add_sources_sends_file_list(env):
    mcp, _, _, fake = env
    fake.handlers["add_sources"] = {"fileset": "sources_1", "added": 2, "top": "top"}
    resp = await _call(mcp, "add_sources", {"files": ["/a.v", "/b.v"]})
    assert resp["ok"] is True
    assert fake.received[-1]["params"] == {"files": ["/a.v", "/b.v"]}


async def test_remote_error_maps_to_envelope(env):
    mcp, _, _, fake = env
    fake.handlers["get_project_info"] = lambda req: {
        "status": "error",
        "error": {"code": "NO_PROJECT", "message": "No open project"},
    }
    resp = await _call(mcp, "get_project_info", {})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "NO_PROJECT"


async def test_run_synthesis_launches_without_wait(env):
    mcp, _, _, fake = env
    fake.handlers["run_synthesis"] = {"run": "synth_1", "launched": True,
                                      "status": "Running synth_design"}
    resp = await _call(mcp, "run_synthesis", {"reset": True})
    assert resp["ok"] is True
    params = fake.received[-1]["params"]
    assert params["wait"] is False
    assert params["reset"] is True
    assert "get_run_status" in resp["hint"]


async def test_wait_on_run_polls_until_complete(env):
    mcp, _, _, fake = env
    statuses = iter(["Running route_design", "Running route_design",
                     "route_design Complete!"])
    fake.handlers["get_run_status"] = lambda req: {
        "status": "ok",
        "data": {"run": "impl_1", "status": next(statuses), "progress": 60},
    }
    fake.handlers["get_run_stats"] = {"run": "impl_1", "status": "route_design Complete!",
                                      "wns": -0.12, "tns": -1.5}
    resp = await _call(mcp, "wait_on_run",
                       {"run": "impl_1", "timeout_sec": 5, "poll_sec": 0.01})
    assert resp["ok"] is True
    assert resp["data"]["completed"] is True
    assert resp["data"]["wns"] == -0.12
    assert "FAILED" in resp["hint"]  # negative WNS -> actionable hint


async def test_wait_on_run_reports_failure(env):
    mcp, _, _, fake = env
    fake.handlers["get_run_status"] = {"run": "synth_1",
                                       "status": "synth_design ERROR", "progress": 30}
    resp = await _call(mcp, "wait_on_run", {"run": "synth_1", "poll_sec": 0.01})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "RUN_FAILED"


async def test_wait_on_run_accepts_out_of_date_with_full_progress(env):
    mcp, _, _, fake = env
    fake.handlers["get_run_status"] = {
        "run": "impl_1", "status": "Out-of-date", "progress": 100,
    }
    fake.handlers["get_run_stats"] = {
        "run": "impl_1", "status": "Out-of-date", "wns": 1.09, "tns": 0.0,
    }
    resp = await _call(mcp, "wait_on_run",
                       {"run": "impl_1", "timeout_sec": 5, "poll_sec": 0.01})
    assert resp["ok"] is True
    assert resp["data"]["completed"] is True
    assert "Out-of-date" in resp["hint"]


async def test_wait_on_run_timeout_keeps_run_alive_message(env):
    mcp, _, _, fake = env
    fake.handlers["get_run_status"] = {"run": "impl_1", "status": "Running", "progress": 10}
    resp = await _call(mcp, "wait_on_run",
                       {"run": "impl_1", "timeout_sec": 0.05, "poll_sec": 0.02})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "WAIT_TIMEOUT"


async def test_get_run_status_all_runs(env):
    mcp, _, _, fake = env
    fake.handlers["get_project_info"] = {
        "name": "demo",
        "runs": [{"name": "synth_1", "status": "Complete", "progress": 100}],
    }
    resp = await _call(mcp, "get_run_status", {})
    assert resp["ok"] is True
    assert resp["data"]["runs"][0]["name"] == "synth_1"


async def test_big_report_saved_to_file(env, tmp_path, monkeypatch):
    mcp, _, session, fake = env
    monkeypatch.setenv("VMCPU_HOME", str(tmp_path))

    def drc(req):
        path = req["params"]["path"]
        return {"status": "ok",
                "data": {"path": path, "size_bytes": 12345, "head": "Report DRC"}}

    fake.handlers["get_drc"] = drc
    resp = await _call(mcp, "get_drc", {})
    assert resp["ok"] is True
    assert session.session_id in resp["data"]["path"]
    assert "read_report_section" in resp["hint"]


async def test_read_report_section_slice_and_search(env, tmp_path):
    mcp, *_ = env
    rpt = tmp_path / "x.rpt"
    rpt.write_text("\n".join(f"line {i}" for i in range(1, 101)), encoding="utf-8")

    resp = await _call(mcp, "read_report_section",
                       {"path": str(rpt), "start_line": 10, "max_lines": 5})
    assert resp["ok"] is True
    assert resp["data"]["lines"] == [f"line {i}" for i in range(10, 15)]
    assert "start_line=15" in resp["hint"]

    resp = await _call(mcp, "read_report_section",
                       {"path": str(rpt), "search": r"line 9\d"})
    assert resp["data"]["match_count"] == 10
    assert resp["data"]["matches"][0] == {"line": 90, "text": "line 90"}


async def test_read_report_section_missing_file(env):
    mcp, *_ = env
    resp = await _call(mcp, "read_report_section", {"path": "/no/such.rpt"})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "FILE_NOT_FOUND"


async def test_get_cells_pagination_hint(env):
    mcp, _, _, fake = env
    fake.handlers["get_cells"] = {"pattern": "*", "total": 5000, "returned": 100,
                                  "cells": []}
    resp = await _call(mcp, "get_cells", {})
    assert resp["ok"] is True
    assert "5000" in resp["hint"]


async def test_get_recent_events_reads_session_buffer(env):
    mcp, _, session, _ = env
    session.events.append({"ts": 1.0, "event": "run_complete",
                           "data": {"run": "synth_1"}})
    resp = await _call(mcp, "get_recent_events", {})
    assert resp["ok"] is True
    assert resp["data"]["events"][-1]["event"] == "run_complete"
