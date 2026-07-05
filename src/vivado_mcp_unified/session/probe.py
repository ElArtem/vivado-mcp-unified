"""Liveness probe for the TCL plugin.

A port counts as "alive vmcp plugin" only after a full protocol round-trip:
we send a real `ping` request (NDJSON) and require a `result` that echoes our
request id. Checking only that the TCP port accepts a connection is not
enough — the socket can be owned by an unrelated service, or Vivado can be
wedged while its socket stays open (lesson from the mapleleaves donor).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass

from .. import config

log = logging.getLogger("vivado-mcp-unified.probe")


@dataclass
class ProbeResult:
    port: int
    alive: bool
    vivado_version: str = ""
    detail: str = ""


async def probe_port(host: str, port: int, timeout: float = config.PROBE_TIMEOUT) -> ProbeResult:
    """Single-port probe with a real ping round-trip. Never raises."""
    req_id = str(uuid.uuid4())
    line = json.dumps({"id": req_id, "type": "request", "command": "ping", "params": {}})
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=timeout
        )
    except (OSError, asyncio.TimeoutError):
        return ProbeResult(port, False, detail="connect failed")

    try:
        writer.write((line + "\n").encode("utf-8"))
        await asyncio.wait_for(writer.drain(), timeout=timeout)
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return ProbeResult(port, False, detail="ping timeout")
            raw = await asyncio.wait_for(reader.readline(), timeout=remaining)
            if not raw:
                return ProbeResult(port, False, detail="connection closed")
            try:
                msg = json.loads(raw.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return ProbeResult(port, False, detail="not vmcp protocol")
            # Skip unrelated notifications; require OUR result (id echo = anti-false-positive)
            if msg.get("type") == "result" and msg.get("id") == req_id:
                data = msg.get("data") or {}
                return ProbeResult(
                    port, msg.get("status") == "ok",
                    vivado_version=str(data.get("vivado_version", "")),
                    detail="ok",
                )
    except (OSError, asyncio.TimeoutError, ConnectionError):
        return ProbeResult(port, False, detail="io error")
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass


async def probe_pool(host: str, ports: list[int] | None = None) -> list[ProbeResult]:
    """Probe the port pool concurrently; returns only alive ports."""
    ports = ports if ports is not None else config.port_pool()
    results = await asyncio.gather(*(probe_port(host, p) for p in ports))
    return [r for r in results if r.alive]
