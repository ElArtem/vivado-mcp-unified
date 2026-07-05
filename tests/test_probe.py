"""Probe: real ping round-trip required, false positives rejected."""

from __future__ import annotations

import asyncio
import json

from vivado_mcp_unified.session.probe import probe_pool, probe_port


async def test_probe_alive(fake_vmcp):
    result = await probe_port("127.0.0.1", fake_vmcp.port)
    assert result.alive
    assert result.vivado_version == "fake-2025.2"


async def test_probe_closed_port():
    result = await probe_port("127.0.0.1", 1)  # privileged port, surely closed
    assert not result.alive


async def test_probe_rejects_non_vmcp_listener():
    """A TCP listener speaking another protocol must not count as alive."""

    async def handler(reader, writer):
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        result = await probe_port("127.0.0.1", port)
        assert not result.alive
    finally:
        server.close()
        await server.wait_closed()


async def test_probe_rejects_silent_listener():
    """Accepts the connection but never answers → probe times out, not alive."""

    async def handler(reader, writer):
        await asyncio.sleep(5)
        writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        result = await probe_port("127.0.0.1", port, timeout=0.3)
        assert not result.alive
    finally:
        server.close()
        await server.wait_closed()


async def test_probe_requires_matching_request_id(fake_vmcp):
    """Response must echo our request id (anti false-positive, mapleleaves lesson).

    The fake echoes ids correctly; a stray-notification server is simulated here.
    """

    async def handler(reader, writer):
        await reader.readline()
        # Answers with a result for a DIFFERENT id, then closes.
        writer.write((json.dumps(
            {"id": "someone-else", "type": "result", "status": "ok", "data": {}}
        ) + "\n").encode())
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        result = await probe_port("127.0.0.1", port, timeout=0.5)
        assert not result.alive
    finally:
        server.close()
        await server.wait_closed()


async def test_probe_pool_filters_alive(fake_vmcp):
    results = await probe_pool("127.0.0.1", [fake_vmcp.port, 1])
    assert [r.port for r in results] == [fake_vmcp.port]
