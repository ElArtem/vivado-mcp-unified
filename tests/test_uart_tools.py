"""UART tools: unit tests against pyserial's virtual loop:// port (no real hardware)."""

from __future__ import annotations

import json
import sys

import pytest
from mcp.server.fastmcp import FastMCP

from vivado_mcp_unified.serial.manager import SerialManager
from vivado_mcp_unified.tools import uart_tools


@pytest.fixture
async def env():
    mcp = FastMCP("test")
    manager = SerialManager()
    uart_tools.register(mcp, manager)
    yield mcp, manager
    await manager.shutdown()


async def _call(mcp: FastMCP, name: str, args: dict) -> dict:
    parts = await mcp.call_tool(name, args)
    content = parts[0] if isinstance(parts, tuple) else parts
    return json.loads(content[0].text)


async def test_uart_open_reports_settings(env):
    mcp, _manager = env
    result = await _call(mcp, "uart_open", {"port": "loop://", "baudrate": 9600})
    assert result["ok"] is True
    assert result["data"]["port"] == "loop://"
    assert result["data"]["baudrate"] == 9600
    assert result["data"]["is_open"] is True


async def test_uart_close_current(env):
    mcp, _manager = env
    opened = await _call(mcp, "uart_open", {"port": "loop://"})
    closed = await _call(mcp, "uart_close", {})
    assert closed["ok"] is True
    assert closed["data"]["closed"] == opened["data"]["connection_id"]


async def test_uart_write_read_roundtrip(env):
    mcp, _manager = env
    await _call(mcp, "uart_open", {"port": "loop://"})
    w = await _call(mcp, "uart_write", {"data": "hello"})
    assert w["ok"] is True
    assert w["data"]["bytes_written"] == 5

    r = await _call(mcp, "uart_read", {"max_bytes": 5, "timeout": 0.5})
    assert r["ok"] is True
    assert r["data"]["data"] == "hello"
    assert r["data"]["bytes_read"] == 5
    assert r["data"]["truncated"] is False


async def test_uart_write_hex_and_read_hex(env):
    mcp, _manager = env
    await _call(mcp, "uart_open", {"port": "loop://"})
    w = await _call(mcp, "uart_write", {"data": "DE AD BE EF", "encoding": "hex"})
    assert w["ok"] is True
    assert w["data"]["bytes_written"] == 4

    r = await _call(mcp, "uart_read", {"max_bytes": 4, "timeout": 0.5, "encoding": "hex"})
    assert r["ok"] is True
    assert r["data"]["data"] == "de ad be ef"


async def test_uart_write_with_newline(env):
    mcp, _manager = env
    await _call(mcp, "uart_open", {"port": "loop://"})
    w = await _call(mcp, "uart_write", {"data": "AT", "newline": "\r\n"})
    assert w["data"]["bytes_written"] == 4

    r = await _call(mcp, "uart_read", {"max_bytes": 4, "timeout": 0.5})
    assert r["data"]["data"] == "AT\r\n"


async def test_uart_send_and_expect_matches(env):
    mcp, _manager = env
    await _call(mcp, "uart_open", {"port": "loop://"})
    r = await _call(mcp, "uart_send_and_expect", {"data": "ping", "expect": "ping", "timeout": 1.0})
    assert r["ok"] is True
    assert r["data"]["matched"] is True
    assert "ping" in r["data"]["received"]


async def test_uart_send_and_expect_no_match_times_out(env):
    mcp, _manager = env
    await _call(mcp, "uart_open", {"port": "loop://"})
    r = await _call(
        mcp, "uart_send_and_expect", {"data": "ping", "expect": "pong", "timeout": 0.3}
    )
    assert r["ok"] is True
    assert r["data"]["matched"] is False


async def test_uart_send_and_expect_without_expect_drains(env):
    mcp, _manager = env
    await _call(mcp, "uart_open", {"port": "loop://"})
    r = await _call(mcp, "uart_send_and_expect", {"data": "hi", "timeout": 0.3})
    assert r["ok"] is True
    assert r["data"]["matched"] is None
    assert r["data"]["received"] == "hi"


async def test_uart_read_without_open_fails(env):
    mcp, _manager = env
    r = await _call(mcp, "uart_read", {})
    assert r["ok"] is False
    assert r["error"]["code"] == "UART"


async def test_uart_open_invalid_parity_fails(env):
    mcp, _manager = env
    r = await _call(mcp, "uart_open", {"port": "loop://", "parity": "X"})
    assert r["ok"] is False
    assert r["error"]["code"] == "UART"


async def test_uart_write_invalid_encoding_fails(env):
    mcp, _manager = env
    await _call(mcp, "uart_open", {"port": "loop://"})
    r = await _call(mcp, "uart_write", {"data": "abc", "encoding": "bogus"})
    assert r["ok"] is False
    assert r["error"]["code"] == "VALUE"


async def test_second_open_becomes_current_but_first_still_addressable(env):
    mcp, manager = env
    await _call(mcp, "uart_open", {"port": "loop://", "connection_id": "a"})
    await _call(mcp, "uart_open", {"port": "loop://", "connection_id": "b"})
    assert manager.current_id == "b"

    # omitted connection_id -> the most recently opened one ("b")
    default_write = await _call(mcp, "uart_write", {"data": "x"})
    assert default_write["ok"] is True
    assert default_write["data"]["connection_id"] == "b"

    # "a" is still open and addressable explicitly
    explicit_write = await _call(mcp, "uart_write", {"data": "x", "connection_id": "a"})
    assert explicit_write["ok"] is True
    assert explicit_write["data"]["connection_id"] == "a"

    unknown = await _call(mcp, "uart_write", {"data": "x", "connection_id": "nope"})
    assert unknown["ok"] is False
    assert unknown["error"]["code"] == "UART"


async def test_list_serial_ports(monkeypatch, env):
    mcp, _manager = env

    class FakePortInfo:
        device = "/dev/ttyUSB0"
        description = "USB Serial"
        hwid = "USB VID:PID=1A86:7523"
        vid = 0x1A86
        pid = 0x7523
        manufacturer = "QinHeng"
        product = "USB Serial"
        serial_number = None

    monkeypatch.setattr(
        "vivado_mcp_unified.tools.uart_tools.list_ports.comports",
        lambda: [FakePortInfo()],
    )
    r = await _call(mcp, "list_serial_ports", {})
    assert r["ok"] is True
    assert r["data"]["ports"][0]["device"] == "/dev/ttyUSB0"
    assert r["data"]["ports"][0]["vid"] == 0x1A86


async def test_list_serial_ports_empty_hint(monkeypatch, env):
    mcp, _manager = env
    monkeypatch.setattr(
        "vivado_mcp_unified.tools.uart_tools.list_ports.comports",
        lambda: [],
    )
    r = await _call(mcp, "list_serial_ports", {})
    assert r["ok"] is True
    assert r["data"]["ports"] == []
    hint = r.get("hint") or ""
    if sys.platform == "win32":
        assert "udev" not in hint.lower()
        assert "COM" in hint or "CH340" in hint or "VCP" in hint
    else:
        assert "udev" in hint.lower()
