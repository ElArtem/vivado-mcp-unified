"""UART tools: open/close pyserial connections, raw read/write, request/response.

Typical flow:
  list_serial_ports -> uart_open(port=...) -> uart_write / uart_read
  (or uart_send_and_expect for one write+response round trip) -> uart_close

Fully independent of Vivado: no start_session/session_id needed. This talks
directly to the OS via pyserial — useful for exercising a UART peripheral on
hardware that was flashed over JTAG (program_device) through a separate
USB-UART cable.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import re
import sys
import time

import serial
from serial.tools import list_ports

from .. import config
from ..serial.manager import SerialError, SerialManager
from .common import clip_text, fail, ok

log = logging.getLogger("vivado-mcp-unified.tools.uart")

_HEX_CLEAN_RE = re.compile(r"[\s:]+")


def _encode(data: str, encoding: str) -> bytes:
    if encoding == "text":
        return data.encode("utf-8")
    if encoding == "hex":
        cleaned = _HEX_CLEAN_RE.sub("", data)
        try:
            return bytes.fromhex(cleaned)
        except ValueError as exc:
            raise ValueError(f"Invalid hex data {data!r}: {exc}") from exc
    raise ValueError(f"Invalid encoding {encoding!r}: use 'text' or 'hex'")


def _byte_period(ser: serial.SerialBase) -> float:
    """Wall-clock time to shift one byte (start+data+parity+stop bits) at the
    port's configured baudrate — used as the pacing gap for paced writes."""
    bits = 1 + ser.bytesize + (0 if ser.parity == serial.PARITY_NONE else 1) + ser.stopbits
    return bits / ser.baudrate


def _decode(payload: bytes, encoding: str) -> str:
    if encoding == "text":
        return payload.decode("utf-8", errors="replace")
    if encoding == "hex":
        return payload.hex(" ")
    raise ValueError(f"Invalid encoding {encoding!r}: use 'text' or 'hex'")


def _uart_tool_errors(func):
    """Convert UART exceptions into the error envelope instead of a raw traceback."""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs) -> str:
        try:
            return await func(*args, **kwargs)
        except SerialError as exc:
            return fail(
                "UART", str(exc),
                hint="list_serial_ports shows available ports; uart_open to (re)connect.",
            )
        except serial.SerialException as exc:
            return fail("UART", str(exc))
        except ValueError as exc:
            return fail("VALUE", str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("unexpected error in uart tool %s", func.__name__)
            return fail("INTERNAL", f"{type(exc).__name__}: {exc}")

    return wrapper


def _empty_ports_hint() -> str:
    if sys.platform == "win32":
        return (
            "No serial ports found. Check the cable and the COM driver "
            "(CH340, CP210x, or FTDI VCP)."
        )
    return (
        "No serial ports found. Check the cable/driver and this user's udev permissions."
    )


def register(mcp, manager: SerialManager) -> None:

    @mcp.tool()
    @_uart_tool_errors
    async def list_serial_ports() -> str:
        """List serial ports available on this machine (USB-UART adapters, etc.).

        Independent of Vivado/start_session — queries the OS directly via
        pyserial. Use the returned `device` path with uart_open. Safe to call
        with nothing open.
        """
        ports = await asyncio.to_thread(lambda: list(list_ports.comports()))
        data = {
            "ports": [
                {
                    "device": p.device,
                    "description": p.description,
                    "hwid": p.hwid,
                    "vid": p.vid,
                    "pid": p.pid,
                    "manufacturer": p.manufacturer,
                    "product": p.product,
                    "serial_number": p.serial_number,
                }
                for p in ports
            ]
        }
        hint = (
            "Use uart_open(port=<device>) to connect."
            if data["ports"]
            else _empty_ports_hint()
        )
        return ok(data, hint=hint)

    @mcp.tool()
    @_uart_tool_errors
    async def uart_open(
        port: str,
        baudrate: int = config.UART_DEFAULT_BAUD,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: float = 1,
        timeout: float = config.UART_DEFAULT_TIMEOUT,
        connection_id: str | None = None,
    ) -> str:
        """Open a UART connection over pyserial (e.g. a USB-UART adapter).

        port: OS device path from list_serial_ports (e.g. '/dev/ttyUSB0',
        'COM3'). parity: 'N'/'E'/'O'/'M'/'S'; stopbits: 1/1.5/2. Independent
        of Vivado — no start_session required. The opened connection becomes
        "current" (connection_id can then be omitted, like Vivado's
        session_id) unless you open several ports at once.
        """
        conn = await manager.open(
            port, baudrate=baudrate, bytesize=bytesize, parity=parity,
            stopbits=stopbits, timeout=timeout, connection_id=connection_id,
        )
        return ok(
            conn.status_dict(),
            hint="Connected. uart_write/uart_read for raw I/O, or "
                 "uart_send_and_expect for a request/response round trip.",
        )

    @mcp.tool()
    @_uart_tool_errors
    async def uart_close(connection_id: str | None = None) -> str:
        """Close a UART connection opened by uart_open (the current one by default)."""
        data = await manager.close(connection_id)
        return ok(data)

    @mcp.tool()
    @_uart_tool_errors
    async def uart_write(
        data: str,
        encoding: str = "text",
        newline: str | None = None,
        paced: bool = False,
        connection_id: str | None = None,
    ) -> str:
        """Write raw bytes to an open UART connection.

        encoding: 'text' (UTF-8) or 'hex' (e.g. 'DE AD BE EF' or 'deadbeef').
        newline: optional suffix appended after encoding, e.g. '\\n' or
        '\\r\\n' for line-oriented protocols (AT commands, CLI prompts).
        paced: send byte-by-byte with a pause (~1 byte period) between bytes
        instead of one bulk write. A multi-byte payload sent in bulk can reach
        a simple DUT (e.g. a UART echo core with only a single-byte TX
        holding register, no FIFO) back-to-back and drop/corrupt bytes it had
        no time to latch — set paced=true for such targets (single writes are
        unaffected either way). Requires uart_open first.
        """
        conn = manager.get(connection_id)
        payload = _encode(data, encoding)
        if newline:
            payload += newline.encode("utf-8")
        delay = _byte_period(conn.ser) if paced else 0.0
        n = await conn.write_bytes(payload, inter_byte_delay=delay)
        return ok({"connection_id": conn.connection_id, "bytes_written": n})

    @mcp.tool()
    @_uart_tool_errors
    async def uart_read(
        max_bytes: int = 4096,
        timeout: float | None = None,
        encoding: str = "text",
        connection_id: str | None = None,
    ) -> str:
        """Read whatever data has arrived on an open UART connection.

        Blocks up to `timeout` seconds (default: the port's own configured
        timeout) waiting for data, then returns what's available — an empty
        result means nothing arrived in time, not an error. encoding picks
        how `data` is formatted: 'text' (UTF-8, best-effort) or 'hex'.
        """
        conn = manager.get(connection_id)
        max_bytes = min(max_bytes, config.UART_MAX_READ_BYTES)
        read_timeout = timeout if timeout is not None else conn.ser.timeout
        payload = await conn.read_bytes(max_bytes, read_timeout)
        text, truncated = clip_text(_decode(payload, encoding))
        return ok({
            "connection_id": conn.connection_id,
            "bytes_read": len(payload),
            "data": text,
            "truncated": truncated,
        })

    @mcp.tool()
    @_uart_tool_errors
    async def uart_send_and_expect(
        data: str,
        expect: str | None = None,
        encoding: str = "text",
        newline: str | None = None,
        timeout: float = 2.0,
        paced: bool = False,
        connection_id: str | None = None,
    ) -> str:
        """Write then read in one call — the common request/response pattern.

        Sends `data` (+ newline if given), then reads until `expect` (a plain
        substring, matched against the decoded text/hex) appears or `timeout`
        seconds elapse, whichever first. Without `expect`, just drains
        whatever arrives within `timeout`. matched=false on timeout without a
        match is not a tool error — try a longer timeout or check the wiring/
        baudrate (e.g. an echo/loopback design should match its own input).
        paced: see uart_write — set true for a multi-byte payload against a
        DUT with a single-byte TX holding register (no FIFO).
        """
        conn = manager.get(connection_id)
        payload = _encode(data, encoding)
        if newline:
            payload += newline.encode("utf-8")
        delay = _byte_period(conn.ser) if paced else 0.0
        await conn.write_bytes(payload, inter_byte_delay=delay)

        cap = config.UART_MAX_READ_BYTES
        buf = bytearray()
        matched: bool | None = None if expect is None else False

        if expect is None:
            buf.extend(await conn.read_bytes(cap, timeout))
        else:
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                chunk = await conn.read_bytes(cap - len(buf) or 1, min(0.2, remaining))
                if chunk:
                    buf.extend(chunk)
                    if expect in _decode(bytes(buf), encoding):
                        matched = True
                        break
                    if len(buf) >= cap:
                        break

        text, truncated = clip_text(_decode(bytes(buf), encoding))
        return ok({
            "connection_id": conn.connection_id,
            "sent_bytes": len(payload),
            "received": text,
            "bytes_read": len(buf),
            "truncated": truncated,
            "matched": matched,
        })
