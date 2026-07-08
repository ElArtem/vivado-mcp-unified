"""Timing constraint tools: clocks, IO delays, timing exceptions.

All of these operate on the CURRENT IN-MEMORY design (a synthesized or
implemented design must be open — e.g. after get_timing_paths or open_run).
They do NOT persist anything by themselves: call write_xdc afterwards to save
the accumulated constraints into an .xdc file, then re-run implementation.
"""

from __future__ import annotations

import time

from .. import config
from ..session.manager import SessionManager
from .common import ok, tool_errors

_PERSIST_HINT = "Constraint applied to the in-memory design only. Persist with write_xdc, then re-run the flow."


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def create_clock(
        port: str,
        period: float,
        name: str | None = None,
        waveform: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Define a primary clock on a port or pin (create_clock).

        period is in ns (e.g. 10.0 for 100 MHz). waveform is optional
        '<rise> <fall>' in ns (e.g. '0 2.5' for 25% duty). Requires an open
        design; the most common fix for 'no clocks found' timing results.
        WARNING: if `name` is given and the port/pin already has a clock
        (e.g. an auto-generated clk_wiz output clock), this does not merge
        with it — it completely overrides it, which can silently break
        constraints written against the original name. Usually best to omit
        `name` on a port that already has one; the response flags this case.
        """
        session = manager.get(session_id)
        params: dict = {"port": port, "period": period}
        if name:
            params["name"] = name
        if waveform:
            params["waveform"] = waveform
        data = await session.send_command("create_clock", params)
        existing = data.get("existing_clock")
        if name and existing:
            hint = (f"WARNING: port/pin already had clock '{existing}' — creating a "
                    f"NAMED clock ('{name}') completely OVERRIDES it rather than "
                    "merging, which can break constraints referencing the old name "
                    "(e.g. clk_wiz's own XDC). Consider omitting name. " + _PERSIST_HINT)
        else:
            hint = _PERSIST_HINT
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def create_generated_clock(
        source: str,
        target: str,
        divide_by: int | None = None,
        multiply_by: int | None = None,
        name: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Define a generated clock derived from another clock pin/port.

        Use for clock dividers implemented in fabric (e.g. a register toggling
        at clk/2): source = the master clock pin, target = the divided clock
        output pin. MMCM/PLL outputs get their clocks automatically — this is
        only for hand-rolled dividers.
        """
        session = manager.get(session_id)
        params: dict = {"source": source, "target": target}
        if divide_by is not None:
            params["divide_by"] = divide_by
        if multiply_by is not None:
            params["multiply_by"] = multiply_by
        if name:
            params["name"] = name
        data = await session.send_command("create_generated_clock", params)
        return ok(data, _PERSIST_HINT)

    @mcp.tool()
    @tool_errors
    async def set_input_delay(
        clock: str,
        port: str,
        delay: float,
        kind: str = "max",
        add: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Constrain external input timing relative to a clock (set_input_delay).

        delay in ns; kind: 'max' (setup, default), 'min' (hold), 'both'.
        add=True appends (-add_delay) instead of replacing — needed when
        constraining the same port against multiple clocks. Typical DDR-style
        interfaces need both a max and a min constraint.
        """
        session = manager.get(session_id)
        data = await session.send_command("set_input_delay", {
            "clock": clock, "port": port, "delay": delay,
            "kind": kind, "add": add})
        return ok(data, _PERSIST_HINT)

    @mcp.tool()
    @tool_errors
    async def set_output_delay(
        clock: str,
        port: str,
        delay: float,
        kind: str = "max",
        add: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Constrain external output timing relative to a clock (set_output_delay).

        Same semantics as set_input_delay but for outputs: delay models the
        external device's setup (max) or hold (min) requirement at the pin.
        """
        session = manager.get(session_id)
        data = await session.send_command("set_output_delay", {
            "clock": clock, "port": port, "delay": delay,
            "kind": kind, "add": add})
        return ok(data, _PERSIST_HINT)

    @mcp.tool()
    @tool_errors
    async def set_false_path(
        from_: str | None = None,
        to: str | None = None,
        through: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Exclude paths from timing analysis (set_false_path).

        At least one of from_/to/through is required; each is a plain object
        name or pattern ('clk_a', 'rst_n', 'sync0_reg*') — Vivado resolves
        names to clocks/ports/cells automatically. Do NOT wrap in
        '[get_clocks ...]' or any other Tcl command — values are passed
        LITERALLY as a string, never Tcl-evaluated. Doing so does not error:
        Vivado treats the whole bracketed text as a literal (non-matching)
        pattern, so the constraint silently matches zero objects and has NO
        EFFECT — verify with report_exceptions whenever a path still shows up
        as failing after applying an exception. Use ONLY for genuinely
        asynchronous paths (properly synchronized CDC, async resets) — a
        false_path on a real synchronous path hides bugs; for related clocks
        prefer set_clock_groups or set_multicycle_path.
        """
        session = manager.get(session_id)
        params: dict = {}
        if from_:
            params["from"] = from_
        if to:
            params["to"] = to
        if through:
            params["through"] = through
        data = await session.send_command("set_false_path", params)
        return ok(data, _PERSIST_HINT)

    @mcp.tool()
    @tool_errors
    async def set_multicycle_path(
        cycles: int,
        from_: str | None = None,
        to: str | None = None,
        through: str | None = None,
        kind: str = "setup",
        start: bool = False,
        end: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Relax a path to N clock cycles (set_multicycle_path).

        For paths where data is sampled every N cycles (slow enables, CE-gated
        logic). from_/to/through take plain names/patterns like set_false_path
        — literal strings, never Tcl-evaluated; '[get_...]' wrappers silently
        match zero objects instead of erroring (verify with
        report_exceptions). kind: 'setup' or 'hold'. IMPORTANT: a setup
        multicycle of N usually needs a matching hold multicycle of N-1 on the
        same path — apply both, or hold is checked against the wrong edge.
        """
        session = manager.get(session_id)
        params: dict = {"cycles": cycles, "kind": kind, "start": start, "end": end}
        if from_:
            params["from"] = from_
        if to:
            params["to"] = to
        if through:
            params["through"] = through
        data = await session.send_command("set_multicycle_path", params)
        return ok(data, _PERSIST_HINT)

    @mcp.tool()
    @tool_errors
    async def set_clock_groups(
        groups: list[list[str]],
        mode: str = "asynchronous",
        name: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Declare clock groups as unrelated (set_clock_groups).

        groups: list of clock-name lists, e.g. [["clk_100"], ["clk_eth"]] cuts
        all paths between the two groups in both directions. mode:
        'asynchronous' (default) or 'exclusive' (muxed clocks that never run
        together). Cleaner than pairwise false_paths for CDC between domains —
        but every crossing must still be properly synchronized in RTL.
        """
        session = manager.get(session_id)
        params: dict = {"groups": groups, "mode": mode}
        if name:
            params["name"] = name
        data = await session.send_command("set_clock_groups", params)
        return ok(data, _PERSIST_HINT)

    @mcp.tool()
    @tool_errors
    async def report_exceptions(session_id: str | None = None) -> str:
        """List all timing exceptions in effect (report_exceptions).

        Shows false paths, multicycle paths, clock groups and which of them
        are actually matching objects. Check this when a constraint 'has no
        effect' — an exception matching zero objects is silently ignored.
        Full report goes to a file; read with read_report_section.
        """
        session = manager.get(session_id)
        directory = config.reports_dir(session.session_id)
        directory.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        path = str(directory / f"exceptions-{stamp}.rpt")
        data = await session.send_command("report_exceptions", {"path": path})
        return ok(data, hint="Full report saved to 'path'; read with read_report_section.")
