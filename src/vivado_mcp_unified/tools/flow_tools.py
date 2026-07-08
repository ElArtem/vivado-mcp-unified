"""Flow tools: synthesis, implementation, bitstream, run management.

Async run model: run_synthesis / run_implementation / generate_bitstream launch
the run and return immediately (the TCL handler is called with wait=false, so
the plugin dispatcher stays free). Progress is polled with get_run_status;
wait_on_run blocks Python-side (polling snapshots) without blocking Vivado's
event loop, so ping/health and quick queries keep working during a run.
"""

from __future__ import annotations

import asyncio
import time

from ..session.manager import SessionManager
from .common import fail, ok, tool_errors

_LAUNCH_TIMEOUT = 120.0  # launch_runs itself (not the run) should be quick
_STATUS_TIMEOUT = 60.0


_WAIT_EXPECT_VALUES = ("auto", "impl", "bitstream")


def _run_status_done(status: str, progress: int | float, expect: str = "auto") -> bool:
    """True when Vivado considers the run finished for the given `expect` phase.

    Relaunching an already-completed run (e.g. generate_bitstream(run='impl_1')
    right after impl_1 finished routing) can leave STATUS reporting the OLD
    phase ("route_design Complete!") for a moment before Vivado updates it to
    reflect the new -to_step — a bare "Complete" substring match would report
    done immediately on that stale snapshot. Live-caught (see CLAUDE.md).
    expect='bitstream' therefore requires the status to explicitly name
    write_bitstream; expect='auto' keeps the old permissive behavior for
    run_synthesis / ad-hoc polling where this race does not apply.
    """
    lower = status.lower()
    if "Out-of-date" in status and progress >= 100:
        # After source/constraint/strategy changes Vivado drops "* Complete!"
        # for "Out-of-date" while keeping PROGRESS at 100 — must not spin
        # until timeout, regardless of which phase we're waiting for.
        return True
    if expect == "bitstream":
        return "write_bitstream" in lower and "complete" in lower
    if expect == "impl":
        if "write_bitstream" in lower:
            return True
        return "complete" in lower and ("route_design" in lower or "impl" in lower)
    return "complete" in lower


def _run_status_failed(status: str) -> bool:
    upper = status.upper()
    return "ERROR" in upper or "FAILED" in upper


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def run_synthesis(
        run: str = "synth_1",
        jobs: int = 4,
        strategy: str | None = None,
        reset: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Launch synthesis and return immediately (non-blocking).

        Track progress with get_run_status or block until done with
        wait_on_run. If the run was already completed, Vivado refuses to
        relaunch — pass reset=true to rerun from scratch (also required after
        source/constraint changes when the run is out-of-date).
        strategy e.g. 'Flow_PerfOptimized_high' (see list_strategies).
        """
        params: dict = {"run": run, "jobs": jobs, "reset": reset, "wait": False}
        if strategy:
            params["strategy"] = strategy
        session = manager.get(session_id)
        data = await session.send_command("run_synthesis", params, timeout=_LAUNCH_TIMEOUT)
        return ok(data, hint=f"Launched. Poll get_run_status(run='{run}') or "
                             f"call wait_on_run(run='{run}') to block until done.")

    @mcp.tool()
    @tool_errors
    async def run_implementation(
        run: str = "impl_1",
        jobs: int = 4,
        strategy: str | None = None,
        reset: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Launch implementation (place & route) and return immediately.

        Requires completed synthesis (Vivado launches it automatically if
        needed, which makes the run longer). Track with get_run_status /
        wait_on_run; on completion check get_timing_summary for WNS/TNS.
        """
        params: dict = {"run": run, "jobs": jobs, "reset": reset, "wait": False}
        if strategy:
            params["strategy"] = strategy
        session = manager.get(session_id)
        data = await session.send_command("run_implementation", params, timeout=_LAUNCH_TIMEOUT)
        return ok(data, hint=f"Launched. wait_on_run(run='{run}', expect='impl'), "
                             "then get_timing_summary.")

    @mcp.tool()
    @tool_errors
    async def generate_bitstream(
        run: str = "impl_1",
        jobs: int = 4,
        reset: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Launch bitstream generation (impl run up to write_bitstream), non-blocking.

        Runs synthesis/implementation first if they are not done. Before
        programming hardware, wait for completion (wait_on_run) and make sure
        there are no timing failures (get_timing_summary: WNS >= 0).
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "generate_bitstream",
            {"run": run, "jobs": jobs, "reset": reset, "wait": False},
            timeout=_LAUNCH_TIMEOUT)
        return ok(data, hint=f"Launched. wait_on_run(run='{run}', timeout_sec=7200, "
                             "expect='bitstream') — bitstream flows can take a long "
                             "time; expect='bitstream' avoids matching a leftover "
                             "'route_design Complete!' from the prior impl run.")

    @mcp.tool()
    @tool_errors
    async def get_run_status(
        run: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Get status/progress of a run (or of ALL runs if run is omitted).

        Instant snapshot; safe to poll every 10-30 s while a run is in flight.
        Status strings: 'Not started', 'Running ...', '<step> Complete!',
        'ERROR ...'. progress is 0-100.
        """
        session = manager.get(session_id)
        if run is not None:
            data = await session.send_command(
                "get_run_status", {"run": run}, timeout=_STATUS_TIMEOUT)
            return ok(data)
        info = await session.send_command("get_project_info", {}, timeout=_STATUS_TIMEOUT)
        return ok({"runs": info.get("runs", [])})

    @mcp.tool()
    @tool_errors
    async def wait_on_run(
        run: str = "impl_1",
        timeout_sec: float = 3600.0,
        poll_sec: float = 10.0,
        expect: str = "auto",
        session_id: str | None = None,
    ) -> str:
        """Block until a run completes or fails (polls status; Vivado stays responsive).

        Use after run_synthesis/run_implementation/generate_bitstream in fully
        automatic flows. Returns final status plus WNS/TNS when available.
        On timeout the run keeps running — this only stops waiting.

        expect narrows what counts as "done", to avoid a stale status snapshot
        from the run's PREVIOUS phase being mistaken for completion right after
        relaunch (e.g. generate_bitstream on an already-routed run can briefly
        still report "route_design Complete!"): 'bitstream' requires
        write_bitstream in the status, 'impl' requires a route/impl-phase
        Complete, 'auto' (default, for run_synthesis) accepts any Complete.
        """
        if expect not in _WAIT_EXPECT_VALUES:
            return fail(
                "INVALID_PARAMS",
                f"expect must be one of {_WAIT_EXPECT_VALUES}, got {expect!r}")
        session = manager.get(session_id)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        last: dict = {}
        while True:
            last = await session.send_command(
                "get_run_status", {"run": run}, timeout=_STATUS_TIMEOUT)
            status = str(last.get("status", ""))
            progress = last.get("progress", 0)
            if _run_status_done(status, progress, expect):
                stats = await session.send_command(
                    "get_run_stats", {"run": run}, timeout=_STATUS_TIMEOUT)
                session.events.append({"ts": time.time(), "event": "run_complete",
                                       "data": {"run": run, "status": status}})
                wns = stats.get("wns")
                hint = None
                if "Out-of-date" in status:
                    hint = ("Run finished but is now Out-of-date (project changed during "
                            "or after the run). Re-launch with reset=true.")
                elif isinstance(wns, (int, float)) and wns < 0:
                    hint = (f"Timing FAILED (WNS={wns}). See get_timing_paths and "
                            "consider another strategy (list_strategies).")
                return ok({"run": run, "status": status, "completed": True, **stats}, hint)
            if _run_status_failed(status):
                session.events.append({"ts": time.time(), "event": "run_failed",
                                       "data": {"run": run, "status": status}})
                return fail(
                    "RUN_FAILED", f"Run {run} failed: {status}",
                    hint="Check get_messages(severity='ERROR') for the cause.")
            if loop.time() + poll_sec > deadline:
                return fail(
                    "WAIT_TIMEOUT",
                    f"Run {run} still '{status}' after {timeout_sec:.0f}s (it keeps running).",
                    hint="Poll get_run_status later or call wait_on_run again.")
            await asyncio.sleep(poll_sec)

    @mcp.tool()
    @tool_errors
    async def reset_run(run: str = "synth_1", session_id: str | None = None) -> str:
        """Reset a run to 'Not started' so it can be relaunched from scratch.

        Resetting synth also invalidates dependent impl results. Usually not
        needed directly: run_synthesis/run_implementation accept reset=true.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("reset_run", {"run": run}))

    @mcp.tool()
    @tool_errors
    async def list_strategies(flow: str = "impl", session_id: str | None = None) -> str:
        """List available strategies for a flow ('synth' or 'impl').

        Use when timing fails with the default strategy: e.g.
        'Performance_Explore' or 'Performance_ExtraTimingOpt' for impl. Apply
        via set_run_strategy or the strategy param of run_* tools.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("list_strategies", {"flow": flow}))

    @mcp.tool()
    @tool_errors
    async def set_run_strategy(
        run: str,
        strategy: str,
        reset: bool = True,
        session_id: str | None = None,
    ) -> str:
        """Set the strategy of a run (resets the run first by default).

        Alternative to passing strategy directly to run_synthesis /
        run_implementation. reset=false only changes the property (Vivado may
        refuse to relaunch a completed run without a reset).
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "set_run_strategy", {"run": run, "strategy": strategy, "reset": reset}))

    @mcp.tool()
    @tool_errors
    async def get_run_stats(run: str = "impl_1", session_id: str | None = None) -> str:
        """Get a completed run's summary: strategy, status, WNS/TNS/WHS/THS, wall time.

        Cheap (cached run properties, no design open). Ideal for comparing
        strategies after several runs. For failing paths detail use
        get_timing_paths.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("get_run_stats", {"run": run}))
