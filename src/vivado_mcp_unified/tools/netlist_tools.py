"""Netlist query tools: cells, nets, ports, clocks, hierarchy.

All queries need an open design; the plugin auto-opens synth_1 if none is
open (first call after synthesis may take a moment). All list queries are
paginated via limit/pattern and report total vs returned counts.
"""

from __future__ import annotations

from ..session.manager import SessionManager
from .common import ok, tool_errors


def _pagination_hint(data: dict, what: str) -> str | None:
    total = data.get("total")
    returned = data.get("returned")
    if isinstance(total, int) and isinstance(returned, int) and total > returned:
        return (f"{total} {what} matched but only {returned} returned. "
                "Narrow the pattern (e.g. 'cpu/*') instead of raising limit.")
    return None


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def get_cells(
        pattern: str = "*",
        hierarchical: bool = False,
        limit: int = 100,
        session_id: str | None = None,
    ) -> str:
        """List design cells matching a pattern: name + REF_NAME (primitive/module).

        pattern is a Vivado glob ('u_cpu/*', '*fifo*'). hierarchical=true
        searches all levels (can match thousands — keep the pattern tight).
        Prefer specific patterns over paging through everything.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "get_cells", {"pattern": pattern, "hierarchical": hierarchical, "limit": limit})
        return ok(data, _pagination_hint(data, "cells"))

    @mcp.tool()
    @tool_errors
    async def get_nets(
        pattern: str = "*",
        limit: int = 100,
        session_id: str | None = None,
    ) -> str:
        """List design nets matching a glob pattern.

        For fanout problems prefer get_fanout_report; use this to check that
        a specific signal exists / how it was renamed by synthesis.
        """
        session = manager.get(session_id)
        data = await session.send_command("get_nets", {"pattern": pattern, "limit": limit})
        return ok(data, _pagination_hint(data, "nets"))

    @mcp.tool()
    @tool_errors
    async def get_ports(pattern: str = "*", session_id: str | None = None) -> str:
        """List top-level ports: direction, package pin, IO standard.

        The quick way to verify pin assignment took effect (PACKAGE_PIN empty
        = unconstrained port — a common cause of DRC failures at bitstream).
        """
        session = manager.get(session_id)
        return ok(await session.send_command("get_ports", {"pattern": pattern}))

    @mcp.tool()
    @tool_errors
    async def get_clocks(session_id: str | None = None) -> str:
        """List all defined clocks: name, period, source, waveform.

        Empty result after synthesis means no clock constraints — timing
        analysis is meaningless until create_clock is applied.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("get_clocks", {}))

    @mcp.tool()
    @tool_errors
    async def get_design_hierarchy(
        max_depth: int = 3,
        session_id: str | None = None,
    ) -> str:
        """Get the module hierarchy tree from the top, down to max_depth levels.

        Good first look at an unfamiliar design. Start with max_depth=2-3;
        deep hierarchies get big fast. Then zoom in with
        get_cells(pattern='<instance>/*').
        """
        session = manager.get(session_id)
        return ok(await session.send_command("get_design_hierarchy", {"max_depth": max_depth}))
