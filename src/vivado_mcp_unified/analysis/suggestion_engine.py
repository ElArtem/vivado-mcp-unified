"""Next-step suggestion engine: infer what to do next from project state.

Decision table ported from mapleleavessssssss/vivado-mcp (MIT) and rewritten
for the vivado-mcp-unified toolset. Rules are evaluated top-down, first match
wins:

  1. no project open          -> open_project / create_project
  2. no sources               -> add_sources
  3. no top module            -> set_top
  4. no XDC                   -> add_constraints
  4.5 testbench, never sim'd  -> launch_simulation first
  5. not synthesized          -> xdc_lint + run_synthesis
  6. synthesis failed         -> get_critical_warnings
  7. synthesized, no impl     -> run_implementation
  8. implementation failed    -> get_critical_warnings
  9. routed, no bitstream     -> check_bitstream_readiness + generate_bitstream
 10. bitstream done           -> program the board (run_tcl hardware flow)
 11. run in progress          -> wait_on_run / get_run_status
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class ProjectState:
    """Snapshot of project state, built from the plugin's get_project_info
    (name/part/top/counts/runs) by the tool layer."""

    project_name: str = ""
    project_dir: str = ""
    part: str = ""
    top: str = ""
    synth_status: str = ""
    impl_status: str = ""
    source_count: int = 0
    constraint_count: int = 0
    sim_count: int = 0          # files unique to sim_1 (testbenches)
    error: str = ""             # non-empty when no project is open


@dataclass
class Suggestion:
    """A single suggested next action."""

    stage: str                                      # matched rule key
    summary: str                                    # one-line conclusion
    reasons: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)  # tool calls to run next


def _has_sim_products(state: ProjectState) -> bool:
    """True if <project_dir>/<name>.sim contains behavioral sim products.

    The MCP server runs on the same host as Vivado, so a plain filesystem
    check is enough.
    """
    if not state.project_dir or not state.project_name:
        return False
    sim_root = Path(state.project_dir) / f"{state.project_name}.sim"
    try:
        return any(sim_root.glob("*/behav"))
    except OSError as e:
        logger.warning("cannot inspect %s, assuming no sim products: %s",
                       sim_root, e)
        return False


def suggest_next(state: ProjectState) -> Suggestion:
    """Derive the next recommended step from the current project state."""
    # Rule 1: no project
    if state.error or not state.project_name:
        return Suggestion(
            stage="no_project",
            summary="No Vivado project is open.",
            reasons=[f"get_project_info: {state.error or 'empty project name'}"],
            actions=[
                "open_project(path='<path/to/project.xpr>')  # existing project",
                "create_project(name=..., directory=..., part=...)  # new one",
            ],
        )

    # Rule 2: no sources
    if state.source_count == 0:
        return Suggestion(
            stage="no_source",
            summary="Project is open but has no source files.",
            reasons=[f"sources_1 of '{state.project_name}' is empty"],
            actions=[
                "Write the RTL files (.v/.sv/.vhd), then "
                "add_sources(files=[...])",
            ],
        )

    # Rule 3: no top module
    if not state.top.strip():
        return Suggestion(
            stage="no_top",
            summary="Top module is not set.",
            reasons=[f"{state.source_count} source files but TOP is empty"],
            actions=["set_top(top='<module_name>')"],
        )

    # Rule 4: no constraints
    if state.constraint_count == 0:
        return Suggestion(
            stage="no_xdc",
            summary="No XDC constraint files added yet.",
            reasons=[f"top '{state.top}' is set but constrs_1 is empty"],
            actions=[
                "Copy the board's master .xdc (vendor repo) or write one, then "
                "add_constraints(files=['<board>.xdc'])",
                "xdc_lint() afterwards to catch mistakes before synthesis",
            ],
        )

    synth = state.synth_status or ""
    impl = state.impl_status or ""

    # Rule 4.5: testbench exists, behavioral sim never ran -> simulate first
    if ("Complete" not in synth and "ERROR" not in synth.upper()
            and state.sim_count > 0 and not _has_sim_products(state)):
        return Suggestion(
            stage="ready_to_sim",
            summary="Testbench found but never simulated - verify logic in "
                    "xsim before spending time on synthesis.",
            reasons=[
                f"sim_1 has {state.sim_count} own file(s), no products under "
                f"{state.project_name}.sim",
                f"synth_1 status: {synth or 'Not started'}",
            ],
            actions=[
                "launch_simulation()",
                "run_simulation(time='10us')  # or 'all' if the tb has $finish",
                "close_simulation() when done, then run_synthesis()",
            ],
        )

    # Rule 5: not synthesized
    if "Complete" not in synth and "ERROR" not in synth.upper():
        actions = [
            "xdc_lint()  # <1s static check, catches pin/IOSTANDARD mistakes",
            "run_synthesis() then wait_on_run(run='synth_1')",
        ]
        if state.sim_count == 0:
            actions.append(
                "Note: sim_1 has no testbench - consider adding one and "
                "launch_simulation() before committing to hardware.")
        return Suggestion(
            stage="ready_to_synth",
            summary="Sources + top + XDC ready; synthesis is the next step.",
            reasons=[f"synth_1 status: {synth or 'Not started'}"],
            actions=actions,
        )

    # Rule 6: synthesis failed
    if "ERROR" in synth.upper():
        return Suggestion(
            stage="synth_failed",
            summary="Synthesis failed - inspect the errors first.",
            reasons=[f"synth_1 status: {synth}"],
            actions=[
                "get_critical_warnings(run_name='synth_1')",
                "fix RTL/XDC, then reset_run(run='synth_1') + run_synthesis()",
            ],
        )

    # Rule 7: synthesized, implementation not started
    if "Complete" in synth and (not impl or "Not started" in impl):
        return Suggestion(
            stage="ready_to_impl",
            summary="Synthesis complete; run implementation next.",
            reasons=[f"synth_1: {synth}; impl_1: {impl or '(no run)'}"],
            actions=[
                "get_utilization()  # keep usage below ~90% to avoid congestion",
                "run_implementation() then wait_on_run(run='impl_1')",
            ],
        )

    # Rule 8: implementation failed
    if "ERROR" in impl.upper():
        return Suggestion(
            stage="impl_failed",
            summary="Implementation failed (place or route stage).",
            reasons=[f"impl_1 status: {impl}"],
            actions=[
                "get_critical_warnings(run_name='impl_1')",
                "common causes: XDC pin conflicts / timing / over-utilization",
                "fix, then reset_run(run='impl_1') + run_implementation()",
            ],
        )

    # Rules 9/10: routed
    if "route_design Complete" in impl or "write_bitstream Complete" in impl:
        if "write_bitstream Complete" in impl:
            return Suggestion(
                stage="ready_to_program",
                summary="Bitstream generated - ready to program the board.",
                reasons=[f"impl_1: {impl}"],
                actions=[
                    "parse_bit_header(...) to sanity-check part vs board",
                    "program via run_tcl (open_hw_manager / connect_hw_server "
                    "/ program_hw_devices) until dedicated hardware tools land",
                ],
            )
        return Suggestion(
            stage="ready_to_bitstream",
            summary="Routing complete - bitstream generation is next.",
            reasons=[f"impl_1: {impl}"],
            actions=[
                "get_timing_summary()  # confirm WNS >= 0",
                "check_bitstream_readiness()  # READY / WARN / BLOCK gate",
                "generate_bitstream() then wait_on_run(run='impl_1')",
            ],
        )

    # Rule 11: run in flight
    if "Running" in impl or "Running" in synth:
        running = "impl_1" if "Running" in impl else "synth_1"
        return Suggestion(
            stage="run_in_progress",
            summary=f"{running} is currently running.",
            reasons=[f"synth_1: {synth}; impl_1: {impl}"],
            actions=[
                f"wait_on_run(run='{running}') or poll get_run_status()",
            ],
        )

    # Fallback
    return Suggestion(
        stage="unknown",
        summary="Could not infer a specific next step from run states.",
        reasons=[f"synth_1: {synth}", f"impl_1: {impl}"],
        actions=["get_project_info()", "get_run_status()"],
    )
