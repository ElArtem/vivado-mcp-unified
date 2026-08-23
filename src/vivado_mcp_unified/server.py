"""vivado-mcp-unified MCP server (stdio).

Registered tool groups: session lifecycle + run_tcl (session_tools), project
management (project_tools), synth/impl/bitstream flow (flow_tools), reports
(report_tools), netlist queries (netlist_tools), xsim simulation (sim_tools),
diagnostics (diag_tools), XDC lint/fix (xdc_tools), offline parsers
(offline_tools), timing constraints (constraint_tools), JTAG/ILA/VIO/AXI
hardware access (hardware_tools), UART over pyserial (uart_tools).
"""

from __future__ import annotations

import logging
import sys

from mcp.server.fastmcp import FastMCP

from . import config
from .serial.manager import SerialManager
from .session.manager import SessionManager
from .tools import (
    constraint_tools,
    diag_tools,
    flow_tools,
    hardware_tools,
    netlist_tools,
    offline_tools,
    project_tools,
    report_tools,
    session_tools,
    sim_tools,
    uart_tools,
    xdc_tools,
)

log = logging.getLogger("vivado-mcp-unified.server")

INSTRUCTIONS = """\
Vivado MCP server. Workflow:
1. start_session — 'attach' to a running Vivado, or spawn one ('gui'/'headless').
2. open_project (or create_project + add_sources), then flow tools:
   run_synthesis / run_implementation / generate_bitstream launch async;
   track with get_run_status or block with wait_on_run.
3. After a run: get_timing_summary (WNS), get_utilization, get_messages on errors.
   Big reports (drc/power/cdc/...) go to files — read with read_report_section.
   Simulation: launch_simulation, run_simulation (bounded time chunks),
   get_signal_values / get_scopes to inspect, close_simulation when done.
   Diagnostics: get_next_suggestion when unsure what to do; a failed run ->
   get_critical_warnings; negative slack -> analyze_timing_failure; before
   bitstream/flash -> check_bitstream_readiness; XDC -> xdc_lint/xdc_auto_fix.
   Offline (no session): parse_xpr/parse_bit_header/parse_ltx/parse_report_file,
   compare_xci, verilog_compile_check, manage_project_files (copy/move/rename).
   Checkpoints: manage_checkpoints — list/clean offline; write/open/open_run/close
   with a session (prefer this over run_tcl for DCP work).
   Constraints (create_clock, set_false_path, ...) act on the open in-memory
   design; persist with write_xdc, then re-run the flow.
   Hardware: connect_hw -> program_device; ILA capture: arm_ila (with trigger)
   -> wait_ila -> read_ila_data; VIO: get_vio/set_vio; AXI: axi_read/axi_write.
   UART (independent of Vivado, a separate USB-UART cable, no start_session
   needed): list_serial_ports -> uart_open -> uart_write/uart_read (or
   uart_send_and_expect for one write+response round trip) -> uart_close.
4. Prefer dedicated tools over run_tcl; run_tcl is the escape hatch for the rest.
5. session_status diagnoses a stuck/dead session; stop_session cleans up.
Spawned Vivado processes are children of this server; attach mode never owns
the user's Vivado.
"""


def build_server() -> tuple[FastMCP, SessionManager, SerialManager]:
    logging.basicConfig(
        level=config.LOG_LEVEL,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,  # stdout belongs to the MCP stdio transport
    )
    manager = SessionManager()
    serial_manager = SerialManager()
    mcp = FastMCP("vivado-mcp-unified", instructions=INSTRUCTIONS)
    session_tools.register(mcp, manager)
    project_tools.register(mcp, manager)
    flow_tools.register(mcp, manager)
    report_tools.register(mcp, manager)
    netlist_tools.register(mcp, manager)
    sim_tools.register(mcp, manager)
    diag_tools.register(mcp, manager)
    xdc_tools.register(mcp, manager)
    offline_tools.register(mcp, manager)
    constraint_tools.register(mcp, manager)
    hardware_tools.register(mcp, manager)
    uart_tools.register(mcp, serial_manager)
    return mcp, manager, serial_manager


def serve() -> None:
    mcp, manager, serial_manager = build_server()
    try:
        mcp.run(transport="stdio")
    finally:
        # Best-effort teardown of spawned Vivados / open UART ports on exit.
        import asyncio

        try:
            asyncio.run(manager.shutdown())
        except Exception:  # noqa: BLE001
            log.exception("shutdown cleanup failed")
        try:
            asyncio.run(serial_manager.shutdown())
        except Exception:  # noqa: BLE001
            log.exception("uart shutdown cleanup failed")
