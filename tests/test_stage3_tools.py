"""Stage 3 tools: xsim simulation wrappers over the plugin."""

from __future__ import annotations

import json

import pytest
from mcp.server.fastmcp import FastMCP

from vivado_mcp_unified.session.manager import SessionManager
from vivado_mcp_unified.tools import session_tools, sim_tools


@pytest.fixture
async def env(fake_vmcp):
    mcp = FastMCP("test")
    manager = SessionManager()
    for mod in (session_tools, sim_tools):
        mod.register(mcp, manager)
    session = await manager.start_session(mode="attach", port=fake_vmcp.port)
    yield mcp, manager, session, fake_vmcp
    await manager.shutdown()


async def _call(mcp: FastMCP, name: str, args: dict) -> dict:
    parts = await mcp.call_tool(name, args)
    content = parts[0] if isinstance(parts, tuple) else parts
    return json.loads(content[0].text)


async def test_launch_simulation_passes_mode_and_top(env):
    mcp, _, _, fake = env
    fake.handlers["launch_simulation"] = {
        "mode": "behavioral", "top": "tb_blinky",
        "time": "1000 ns", "log_path": "/p/sim_1/behav/xsim/simulate.log",
    }
    resp = await _call(mcp, "launch_simulation",
                       {"mode": "behavioral", "top": "tb_blinky"})
    assert resp["ok"] is True
    req = fake.received[-1]
    assert req["command"] == "launch_simulation"
    assert req["params"] == {"mode": "behavioral", "fileset": "sim_1",
                             "top": "tb_blinky"}
    assert "run_simulation" in resp["hint"]


async def test_run_simulation_clips_log_tail(env):
    mcp, _, _, fake = env
    fake.handlers["run_simulation"] = {
        "ran": "100ns", "time": "1100 ns",
        "log_path": "/p/simulate.log", "log_tail": "x" * 10_000,
    }
    resp = await _call(mcp, "run_simulation", {"time": "100ns"})
    assert resp["ok"] is True
    assert fake.received[-1]["params"] == {"time": "100ns"}
    assert resp["data"]["log_tail_truncated"] is True
    assert len(resp["data"]["log_tail"]) < 5_000
    assert "truncated" in resp["data"]["log_tail"]


async def test_get_signal_values_pagination_hint(env):
    mcp, _, _, fake = env
    fake.handlers["get_signal_values"] = {
        "pattern": "/tb/dut/*", "radix": "hex", "time": "500 ns",
        "total": 120, "returned": 50,
        "signals": [{"name": "/tb/dut/clk", "value": "1"}],
    }
    resp = await _call(mcp, "get_signal_values", {"pattern": "/tb/dut/*"})
    assert resp["ok"] is True
    assert "70 more signals" in resp["hint"]
    assert fake.received[-1]["params"]["limit"] == 50


async def test_add_signals_to_wave_sends_list(env):
    mcp, _, _, fake = env
    fake.handlers["add_wave_signals"] = {
        "added": 2,
        "results": [{"signal": "/tb/clk", "ok": True},
                    {"signal": "/tb/led", "ok": True}],
    }
    resp = await _call(mcp, "add_signals_to_wave",
                       {"signals": ["/tb/clk", "/tb/led"]})
    assert resp["ok"] is True
    assert fake.received[-1]["params"] == {"signals": ["/tb/clk", "/tb/led"]}


async def test_no_simulation_error_maps_to_envelope(env):
    mcp, _, _, fake = env
    fake.handlers["get_simulation_time"] = lambda req: {
        "status": "error",
        "error": {"code": "NO_SIMULATION",
                  "message": "No active simulation. Call launch_simulation first."},
    }
    resp = await _call(mcp, "get_simulation_time", {})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "NO_SIMULATION"


async def test_breakpoint_params(env):
    mcp, _, _, fake = env
    fake.handlers["add_breakpoint"] = {"file": "/src/tb.v", "line": 42, "bp": "bp1"}
    resp = await _call(mcp, "add_breakpoint", {"file": "/src/tb.v", "line": 42})
    assert resp["ok"] is True
    assert fake.received[-1]["params"] == {"file": "/src/tb.v", "line": 42}
