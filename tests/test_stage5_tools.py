"""Stage 5 tools: constraint and hardware wrappers over the fake plugin."""

from __future__ import annotations

import json

import pytest
from mcp.server.fastmcp import FastMCP

from vivado_mcp_unified.session.manager import SessionManager
from vivado_mcp_unified.tools import (
    constraint_tools,
    hardware_tools,
    session_tools,
)


@pytest.fixture
async def env(fake_vmcp):
    mcp = FastMCP("test")
    manager = SessionManager()
    session_tools.register(mcp, manager)
    constraint_tools.register(mcp, manager)
    hardware_tools.register(mcp, manager)
    await manager.start_session(mode="attach", port=fake_vmcp.port)
    yield mcp, manager, fake_vmcp
    await manager.shutdown()


async def _call(mcp: FastMCP, name: str, args: dict) -> dict:
    parts = await mcp.call_tool(name, args)
    content = parts[0] if isinstance(parts, tuple) else parts
    return json.loads(content[0].text)


def _last_params(fake, command: str) -> dict:
    for req in reversed(fake.received):
        if req.get("command") == command:
            return req.get("params", {})
    raise AssertionError(f"command {command} never sent")


# ------------------------------------------------------------- constraints --

async def test_create_clock_passes_params(env):
    mcp, _, fake = env
    fake.handlers["create_clock"] = {"port": "clk", "period": 10.0, "name": "sys_clk"}
    resp = await _call(mcp, "create_clock",
                       {"port": "clk", "period": 10.0, "name": "sys_clk"})
    assert resp["ok"] is True
    assert "write_xdc" in resp["hint"]
    sent = _last_params(fake, "create_clock")
    assert sent == {"port": "clk", "period": 10.0, "name": "sys_clk"}


async def test_set_false_path_renames_from(env):
    mcp, _, fake = env
    fake.handlers["set_false_path"] = {"applied": True}
    resp = await _call(mcp, "set_false_path",
                       {"from_": "[get_clocks clk_a]", "to": "[get_clocks clk_b]"})
    assert resp["ok"] is True
    sent = _last_params(fake, "set_false_path")
    assert sent == {"from": "[get_clocks clk_a]", "to": "[get_clocks clk_b]"}


async def test_set_multicycle_path_defaults(env):
    mcp, _, fake = env
    fake.handlers["set_multicycle_path"] = {"cycles": 2, "kind": "setup", "applied": True}
    resp = await _call(mcp, "set_multicycle_path",
                       {"cycles": 2, "from_": "[get_pins a/C]"})
    assert resp["ok"] is True
    sent = _last_params(fake, "set_multicycle_path")
    assert sent["cycles"] == 2
    assert sent["kind"] == "setup"
    assert sent["from"] == "[get_pins a/C]"
    assert "to" not in sent


async def test_set_clock_groups_nested_lists(env):
    mcp, _, fake = env
    fake.handlers["set_clock_groups"] = {"mode": "asynchronous", "groups": 2,
                                         "applied": True}
    resp = await _call(mcp, "set_clock_groups",
                       {"groups": [["clk_100"], ["clk_eth", "clk_eth90"]]})
    assert resp["ok"] is True
    sent = _last_params(fake, "set_clock_groups")
    assert sent["groups"] == [["clk_100"], ["clk_eth", "clk_eth90"]]
    assert sent["mode"] == "asynchronous"


async def test_constraint_no_design_error(env):
    mcp, _, fake = env
    fake.handlers["create_clock"] = lambda req: {
        "type": "result", "status": "error",
        "error": {"code": "NO_DESIGN",
                  "message": "No design open. Run synthesis or open_run first."}}
    resp = await _call(mcp, "create_clock", {"port": "clk", "period": 10.0})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "NO_DESIGN"


async def test_report_exceptions_writes_path(env):
    mcp, _, fake = env
    fake.handlers["report_exceptions"] = lambda req: {
        "type": "result", "status": "ok",
        "data": {"path": req["params"]["path"], "head": "Exceptions..."}}
    resp = await _call(mcp, "report_exceptions", {})
    assert resp["ok"] is True
    assert resp["data"]["path"].endswith(".rpt")


# ---------------------------------------------------------------- hardware --

async def test_connect_hw_defaults(env):
    mcp, _, fake = env
    fake.handlers["connect_hw"] = {
        "server_url": "localhost:3121", "current_target": "t0",
        "current_device": "xc7a100t_0", "targets": ["t0"],
        "devices": ["xc7a100t_0"]}
    resp = await _call(mcp, "connect_hw", {})
    assert resp["ok"] is True
    assert resp["data"]["current_device"] == "xc7a100t_0"
    sent = _last_params(fake, "connect_hw")
    assert sent == {"server_url": "localhost:3121"}


async def test_get_hw_info_merges_axi_masters(env):
    mcp, _, fake = env
    fake.handlers["get_hw_info"] = {
        "server": "localhost:3121", "devices": ["xc7a100t_0"],
        "ilas": [], "vios": [], "probe_count": 0}
    fake.handlers["list_hw_axis"] = {
        "count": 1,
        "masters": [{"name": "hw_axi_1", "data_width": 32, "protocol": "AXI4"}]}
    resp = await _call(mcp, "get_hw_info", {})
    assert resp["ok"] is True
    assert resp["data"]["axi_masters"][0]["name"] == "hw_axi_1"


async def test_get_hw_info_axi_failure_is_soft(env):
    mcp, _, fake = env
    fake.handlers["get_hw_info"] = {"server": "localhost:3121", "devices": [],
                                    "ilas": [], "vios": [], "probe_count": 0}
    fake.handlers["list_hw_axis"] = lambda req: {
        "type": "result", "status": "error",
        "error": {"code": "HW_ERROR", "message": "boom"}}
    resp = await _call(mcp, "get_hw_info", {})
    assert resp["ok"] is True
    assert resp["data"]["axi_masters"] == []


async def test_arm_ila_with_trigger_sets_then_arms(env):
    mcp, _, fake = env
    fake.handlers["set_ila_trigger"] = {
        "ila": "hw_ila_1", "probe": "probe0", "operator": "==",
        "radix": "HEX", "value": "AB"}
    fake.handlers["arm_ila"] = {"ila": "hw_ila_1", "armed": True}
    resp = await _call(mcp, "arm_ila", {
        "ila": "ila_1", "trigger_probe": "probe0", "trigger_value": "AB",
        "trigger_radix": "HEX", "data_depth": 1024})
    assert resp["ok"] is True
    assert resp["data"]["armed"] is True
    assert resp["data"]["trigger"]["radix"] == "HEX"
    commands = [r["command"] for r in fake.received]
    assert commands.index("set_ila_trigger") < commands.index("arm_ila")
    assert _last_params(fake, "arm_ila")["data_depth"] == 1024


async def test_arm_ila_without_trigger_skips_set(env):
    mcp, _, fake = env
    fake.handlers["arm_ila"] = {"ila": "hw_ila_1", "armed": True}
    resp = await _call(mcp, "arm_ila", {"ila": "ila_1"})
    assert resp["ok"] is True
    assert "trigger" not in resp["data"]
    assert all(r["command"] != "set_ila_trigger" for r in fake.received)


async def test_wait_ila_timeout_param(env):
    mcp, _, fake = env
    fake.handlers["wait_ila"] = {"ila": "hw_ila_1", "triggered": False,
                                 "status": "PRE_TRIGGER"}
    resp = await _call(mcp, "wait_ila", {"ila": "ila_1", "timeout": 5})
    assert resp["ok"] is True
    assert resp["data"]["triggered"] is False
    assert _last_params(fake, "wait_ila")["timeout"] == 5


async def test_program_device_requires_hw(env):
    mcp, _, fake = env
    fake.handlers["program_device"] = lambda req: {
        "type": "result", "status": "error",
        "error": {"code": "NO_HW_SERVER",
                  "message": "No hw_server connected. Call connect_hw first."}}
    resp = await _call(mcp, "program_device", {"bitstream": "/tmp/x.bit"})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "NO_HW_SERVER"


async def test_axi_read_and_write(env):
    mcp, _, fake = env
    fake.handlers["axi_read"] = {"axi": "hw_axi_1", "addr": "40000000",
                                 "len": 2, "data": "DEADBEEF CAFEBABE"}
    fake.handlers["axi_write"] = {"axi": "hw_axi_1", "addr": "40000000",
                                  "len": 1, "written": True}
    resp = await _call(mcp, "axi_read", {"axi": "axi", "addr": "40000000", "len": 2})
    assert resp["ok"] is True
    assert "DEADBEEF" in resp["data"]["data"]
    resp = await _call(mcp, "axi_write",
                       {"axi": "axi", "addr": "40000000", "data": "12345678"})
    assert resp["ok"] is True
    assert resp["data"]["written"] is True
    assert _last_params(fake, "axi_write")["data"] == "12345678"


async def test_set_vio_params(env):
    mcp, _, fake = env
    fake.handlers["set_vio"] = {"probe": "vio_out0", "vio": "hw_vio_1",
                                "value": "1", "radix": "BINARY",
                                "committed": True}
    resp = await _call(mcp, "set_vio", {"probe": "out0", "value": "1"})
    assert resp["ok"] is True
    assert resp["data"]["committed"] is True
    assert _last_params(fake, "set_vio")["radix"] == "BINARY"
