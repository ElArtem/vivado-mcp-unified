"""Simulation tools (xsim): launch/run/inspect a behavioral or timing sim.

Unlike synthesis/implementation runs, xsim commands execute synchronously
inside Vivado's TCL — while run_simulation is advancing time, the session is
busy. Keep each advance bounded (e.g. a few us of sim time) instead of one
huge run; use time='all' only for testbenches that call $finish.
"""

from __future__ import annotations

from ..session.manager import SessionManager
from .common import clip_text, ok, tool_errors

_LAUNCH_TIMEOUT = 900.0   # compile + elaborate can be slow on big designs
_RUN_TIMEOUT = 600.0
_QUERY_TIMEOUT = 60.0
_LOG_TAIL_LIMIT = 4_000   # chars of simulate.log echoed inline


def _with_log_tail(data: dict) -> dict:
    tail = data.get("log_tail")
    if isinstance(tail, str):
        clipped, truncated = clip_text(tail, _LOG_TAIL_LIMIT)
        data["log_tail"] = clipped
        if truncated:
            data["log_tail_truncated"] = True
    return data


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def launch_simulation(
        mode: str = "behavioral",
        top: str | None = None,
        fileset: str = "sim_1",
        session_id: str | None = None,
    ) -> str:
        """Compile and launch an xsim simulation (closes any previous one).

        mode: 'behavioral' (RTL), 'post_synth_func', 'post_synth_timing',
        'post_impl_func', 'post_impl_timing' (timing modes need a completed
        synth/impl run). top optionally sets the testbench module first.
        Vivado runs the default initial time (usually 1 us) during launch;
        afterwards use run_simulation to advance further.
        """
        params: dict = {"mode": mode, "fileset": fileset}
        if top:
            params["top"] = top
        session = manager.get(session_id)
        data = await session.send_command(
            "launch_simulation", params, timeout=_LAUNCH_TIMEOUT)
        return ok(data, hint="Sim is live. run_simulation advances time; "
                             "get_signal_values / get_scopes inspect state. "
                             "Testbench $display output: see run_simulation's "
                             "log_tail or read_report_section on log_path.")

    @mcp.tool()
    @tool_errors
    async def run_simulation(
        time: str = "100ns",
        timeout_sec: float = _RUN_TIMEOUT,
        session_id: str | None = None,
    ) -> str:
        """Advance the simulation by a time amount (e.g. '100ns', '10us') or 'all'.

        'all' runs until the testbench stops ($finish/$stop or a breakpoint) —
        only use it when the testbench terminates itself, otherwise the session
        blocks until timeout_sec. Returns the new sim time and the tail of
        simulate.log (testbench $display/$error output).
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "run_simulation", {"time": time}, timeout=timeout_sec)
        return ok(_with_log_tail(data),
                  hint="Full log: read_report_section(path=log_path).")

    @mcp.tool()
    @tool_errors
    async def step_simulation(count: int = 1, session_id: str | None = None) -> str:
        """Step the simulation through `count` HDL statements (single-step debug).

        Mostly useful together with breakpoints (add_breakpoint). For plain
        time advance use run_simulation instead.
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "step_simulation", {"count": count}, timeout=_RUN_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def restart_simulation(session_id: str | None = None) -> str:
        """Reset the simulation to time 0 without recompiling.

        Much faster than relaunching; wave/breakpoint setup is kept. Use after
        editing stimulus via forces, or to rerun from a clean state. Source
        code changes DO require launch_simulation again.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("restart_simulation", {},
                                             timeout=_RUN_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def close_simulation(session_id: str | None = None) -> str:
        """Close the current simulation and free its memory.

        Do this before switching simulation modes or when returning to
        synthesis/implementation work; launch_simulation also closes a stale
        sim automatically.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("close_simulation", {},
                                             timeout=_QUERY_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def get_simulation_time(session_id: str | None = None) -> str:
        """Get the current simulation time (e.g. '1000 ns'). Instant."""
        session = manager.get(session_id)
        return ok(await session.send_command("get_simulation_time", {},
                                             timeout=_QUERY_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def get_signal_value(
        signal: str,
        radix: str = "hex",
        session_id: str | None = None,
    ) -> str:
        """Read one signal's current value by full hierarchical path.

        signal e.g. '/tb/dut/counter' (find paths with get_scopes +
        get_simulation_objects). radix: hex, bin, dec, unsigned, ascii.
        For several signals at once use get_signal_values with a pattern.
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "get_signal_value", {"signal": signal, "radix": radix},
            timeout=_QUERY_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def get_signal_values(
        pattern: str = "/*",
        radix: str = "hex",
        limit: int = 50,
        session_id: str | None = None,
    ) -> str:
        """Read values of all signals/ports matching a glob pattern.

        pattern e.g. '/tb/dut/*'. Snapshot at the current sim time — advance
        with run_simulation between reads to observe changes. Capped at
        `limit` signals; narrow the pattern if total exceeds returned.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "get_signal_values",
            {"pattern": pattern, "radix": radix, "limit": limit},
            timeout=_RUN_TIMEOUT)
        hint = None
        total, returned = data.get("total"), data.get("returned")
        if isinstance(total, int) and isinstance(returned, int) and total > returned:
            hint = (f"{total - returned} more signals matched. Narrow the "
                    "pattern or raise limit.")
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def add_signals_to_wave(
        signals: list[str],
        session_id: str | None = None,
    ) -> str:
        """Add signals to the waveform (GUI viewer / WDB database).

        Only signals in the wave are recorded over time; add them BEFORE the
        time range of interest (then restart_simulation + run_simulation to
        capture from 0). Per-signal ok/error is returned.
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "add_wave_signals", {"signals": signals}, timeout=_QUERY_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def get_simulation_objects(
        scope: str = "/",
        filter: str = "all",
        limit: int = 200,
        session_id: str | None = None,
    ) -> str:
        """List signals/ports inside a scope (one hierarchy level).

        filter: 'all', 'signals', 'ports', 'internal'. Use get_scopes first to
        find scope paths like '/tb/dut'. Names returned are full paths usable
        with get_signal_value.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "get_sim_objects",
            {"scope": scope, "filter": filter, "limit": limit},
            timeout=_QUERY_TIMEOUT)
        hint = None
        total, returned = data.get("total"), data.get("returned")
        if isinstance(total, int) and isinstance(returned, int) and total > returned:
            hint = f"{total - returned} more objects in this scope; raise limit."
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def get_scopes(
        parent: str = "/",
        session_id: str | None = None,
    ) -> str:
        """List child scopes (module instances) under a parent scope.

        Start at '/' to see the testbench top, then descend ('/tb', '/tb/dut',
        ...). Scope paths feed get_simulation_objects and signal paths.
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "get_sim_scopes", {"parent": parent}, timeout=_QUERY_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def set_simulation_top(
        top: str,
        fileset: str = "sim_1",
        session_id: str | None = None,
    ) -> str:
        """Set the testbench top module for simulation (sim_1 fileset).

        Needed when the project has several testbenches or auto-detection
        picked the wrong one. Takes effect on the next launch_simulation
        (which also accepts top directly).
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "set_sim_top", {"top": top, "fileset": fileset},
            timeout=_QUERY_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def add_breakpoint(
        file: str,
        line: int,
        session_id: str | None = None,
    ) -> str:
        """Set a breakpoint on an HDL source line (xsim add_bp).

        The sim pauses when execution reaches file:line — then inspect with
        get_signal_values and continue with run_simulation/step_simulation.
        file must be a source path as compiled into the sim.
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "add_breakpoint", {"file": file, "line": line},
            timeout=_QUERY_TIMEOUT))

    @mcp.tool()
    @tool_errors
    async def remove_breakpoints(session_id: str | None = None) -> str:
        """Remove ALL simulation breakpoints."""
        session = manager.get(session_id)
        return ok(await session.send_command("remove_breakpoints", {},
                                             timeout=_QUERY_TIMEOUT))
