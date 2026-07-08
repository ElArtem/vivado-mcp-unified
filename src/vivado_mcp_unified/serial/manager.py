"""SerialManager: named UART connections with a "current" default.

Mirrors session.manager.SessionManager, but for pyserial ports instead of
Vivado TCP sessions — completely independent of start_session/SessionManager.
Most tool calls omit connection_id; they operate on the current connection.
serial.serial_for_url() is used instead of serial.Serial() directly so tests
can open a virtual loop:// port with the exact same code path as a real
/dev/ttyUSB* device.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

import serial

from .. import config

log = logging.getLogger("vivado-mcp-unified.serial")

_CONNECTION_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]{1,64}$")

_PARITY_MAP = {
    "N": serial.PARITY_NONE,
    "E": serial.PARITY_EVEN,
    "O": serial.PARITY_ODD,
    "M": serial.PARITY_MARK,
    "S": serial.PARITY_SPACE,
}
_BYTESIZE_MAP = {5: serial.FIVEBITS, 6: serial.SIXBITS, 7: serial.SEVENBITS, 8: serial.EIGHTBITS}
_STOPBITS_MAP = {1: serial.STOPBITS_ONE, 1.5: serial.STOPBITS_ONE_POINT_FIVE, 2: serial.STOPBITS_TWO}


class SerialError(Exception):
    """UART connection-management error with an actionable message."""


class SerialConnection:
    def __init__(self, connection_id: str, port: str, ser: serial.SerialBase) -> None:
        self.connection_id = connection_id
        self.port = port
        self.ser = ser
        self.opened_at = time.time()
        self.lock = asyncio.Lock()  # serialize I/O on this connection across concurrent tool calls

    def status_dict(self) -> dict:
        return {
            "connection_id": self.connection_id,
            "port": self.port,
            "baudrate": self.ser.baudrate,
            "bytesize": self.ser.bytesize,
            "parity": self.ser.parity,
            "stopbits": self.ser.stopbits,
            "is_open": self.ser.is_open,
            "opened_at": self.opened_at,
        }

    async def write_bytes(self, payload: bytes, inter_byte_delay: float = 0.0) -> int:
        """Write `payload`; if inter_byte_delay > 0, write byte-by-byte with a
        pause between writes instead of one bulk write() call.

        A bulk write() hands the whole payload to the OS/adapter TX buffer,
        which can shift bytes onto the wire back-to-back — a DUT with only a
        single-byte TX holding register (no RX/TX FIFO) can silently drop or
        corrupt bytes it has no time to latch before the next one lands.
        Live-caught on tests/09_UART's echo loop. Pacing writes at the Python
        level creates a real extra gap on the wire, independent of the
        adapter's own buffering.
        """
        async with self.lock:
            if inter_byte_delay > 0 and len(payload) > 1:
                def _write_one(b: bytes) -> int:
                    n = self.ser.write(b)
                    self.ser.flush()
                    return n if n is not None else len(b)

                total = 0
                try:
                    for i in range(len(payload)):
                        total += await asyncio.to_thread(_write_one, payload[i:i + 1])
                        if i != len(payload) - 1:
                            await asyncio.sleep(inter_byte_delay)
                    return total
                except serial.SerialException as exc:
                    raise SerialError(f"Write to {self.port!r} failed: {exc}") from exc

            def _do() -> int:
                n = self.ser.write(payload)
                self.ser.flush()
                return n if n is not None else len(payload)

            try:
                return await asyncio.to_thread(_do)
            except serial.SerialException as exc:
                raise SerialError(f"Write to {self.port!r} failed: {exc}") from exc

    async def read_bytes(self, max_bytes: int, timeout: float) -> bytes:
        """Block up to `timeout` seconds, return whatever arrived (possibly empty)."""
        async with self.lock:
            def _do() -> bytes:
                self.ser.timeout = timeout
                return self.ser.read(max_bytes)

            try:
                return await asyncio.to_thread(_do)
            except serial.SerialException as exc:
                raise SerialError(f"Read from {self.port!r} failed: {exc}") from exc


class SerialManager:
    def __init__(self) -> None:
        self._connections: dict[str, SerialConnection] = {}
        self._current_id: str | None = None
        self._lock = asyncio.Lock()
        self._auto_counter = 0

    # ------------------------------------------------------------------ create
    async def open(
        self,
        port: str,
        *,
        baudrate: int = config.UART_DEFAULT_BAUD,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: float = 1,
        timeout: float = config.UART_DEFAULT_TIMEOUT,
        connection_id: str | None = None,
    ) -> SerialConnection:
        async with self._lock:
            if connection_id is None:
                self._auto_counter += 1
                connection_id = f"uart-{self._auto_counter}"
            if not _CONNECTION_ID_RE.match(connection_id):
                raise SerialError(
                    f"Invalid connection_id {connection_id!r}: use letters, digits, '_', '-' (1-64 chars)"
                )
            existing = self._connections.get(connection_id)
            if existing is not None and existing.ser.is_open:
                raise SerialError(
                    f"Connection {connection_id!r} already open on {existing.port!r}. "
                    "Close it first or pick another connection_id."
                )
            if bytesize not in _BYTESIZE_MAP:
                raise SerialError(f"Invalid bytesize {bytesize!r}: use one of 5/6/7/8")
            if parity.upper() not in _PARITY_MAP:
                raise SerialError(f"Invalid parity {parity!r}: use one of N/E/O/M/S")
            if stopbits not in _STOPBITS_MAP:
                raise SerialError(f"Invalid stopbits {stopbits!r}: use one of 1/1.5/2")

            def _do_open() -> serial.SerialBase:
                return serial.serial_for_url(
                    port,
                    baudrate=baudrate,
                    bytesize=_BYTESIZE_MAP[bytesize],
                    parity=_PARITY_MAP[parity.upper()],
                    stopbits=_STOPBITS_MAP[stopbits],
                    timeout=timeout,
                    write_timeout=timeout,
                )

            try:
                ser = await asyncio.to_thread(_do_open)
            except serial.SerialException as exc:
                raise SerialError(f"Failed to open {port!r}: {exc}") from exc

            conn = SerialConnection(connection_id, port, ser)
            self._connections[connection_id] = conn
            self._current_id = connection_id
            log.info("uart %s opened on %s (baud=%s)", connection_id, port, baudrate)
            return conn

    # ------------------------------------------------------------------ access
    def get(self, connection_id: str | None = None) -> SerialConnection:
        """Resolve a connection: explicit id, else the current one."""
        if connection_id is not None:
            conn = self._connections.get(connection_id)
            if conn is None:
                raise SerialError(
                    f"No UART connection {connection_id!r}. Open: "
                    f"{list(self._connections) or 'none'}. Use uart_open first."
                )
            return conn
        if self._current_id and self._current_id in self._connections:
            return self._connections[self._current_id]
        open_conns = [c for c in self._connections.values() if c.ser.is_open]
        if len(open_conns) == 1:
            return open_conns[0]
        if not self._connections:
            raise SerialError("No open UART connection. Call uart_open(port=...) first.")
        raise SerialError(
            f"Multiple UART connections open ({list(self._connections)}); "
            "pass connection_id explicitly."
        )

    def set_current(self, connection_id: str) -> None:
        if connection_id not in self._connections:
            raise SerialError(f"No UART connection {connection_id!r}")
        self._current_id = connection_id

    @property
    def current_id(self) -> str | None:
        return self._current_id

    def list_connections(self) -> list[dict]:
        return [c.status_dict() for c in self._connections.values()]

    # ------------------------------------------------------------------ close
    async def close(self, connection_id: str | None = None) -> dict:
        conn = self.get(connection_id)
        await asyncio.to_thread(conn.ser.close)
        self._connections.pop(conn.connection_id, None)
        if self._current_id == conn.connection_id:
            self._current_id = next(iter(self._connections), None)
        return {"closed": conn.connection_id, "port": conn.port}

    async def shutdown(self) -> None:
        """Close every open connection (called on server shutdown)."""
        for conn in list(self._connections.values()):
            try:
                await asyncio.to_thread(conn.ser.close)
            except Exception:  # noqa: BLE001
                log.exception("error closing uart connection %s", conn.connection_id)
        self._connections.clear()
        self._current_id = None
