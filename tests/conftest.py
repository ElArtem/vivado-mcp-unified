"""Test helpers: a fake vmcp TCL plugin speaking the NDJSON protocol."""

from __future__ import annotations

import asyncio
import json

import pytest


class FakeVmcpServer:
    """Minimal stand-in for the TCL plugin: answers ping and run_tcl."""

    def __init__(self) -> None:
        self.server: asyncio.AbstractServer | None = None
        self.port: int = 0
        self.received: list[dict] = []
        # command -> dict (static ok-data) or callable(req) -> full response dict.
        self.handlers: dict = {}

    async def start(self) -> FakeVmcpServer:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                req = json.loads(line)
                self.received.append(req)
                resp = self._respond(req)
                writer.write((json.dumps(resp) + "\n").encode())
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    def _respond(self, req: dict) -> dict:
        command = req.get("command")
        rid = req.get("id")
        if command in self.handlers:
            handler = self.handlers[command]
            resp = handler(req) if callable(handler) else \
                {"type": "result", "status": "ok", "data": handler}
            resp = dict(resp)
            resp["id"] = rid
            resp.setdefault("type", "result")
            return resp
        if command == "ping":
            return {"id": rid, "type": "result", "status": "ok",
                    "data": {"pong": True, "vivado_version": "fake-2025.2"}}
        if command == "run_tcl":
            expr = req.get("params", {}).get("expr", "")
            if expr == "boom":
                return {"id": rid, "type": "result", "status": "error",
                        "error": {"code": "TCL_ERROR", "message": "invalid command boom"}}
            return {"id": rid, "type": "result", "status": "ok",
                    "data": {"result": f"echo:{expr}", "type": "string"}}
        return {"id": rid, "type": "result", "status": "error",
                "error": {"code": "UNKNOWN_COMMAND", "message": f"no handler for {command}"}}


@pytest.fixture
async def fake_vmcp():
    server = await FakeVmcpServer().start()
    yield server
    await server.stop()
