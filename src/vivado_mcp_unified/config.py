"""Configuration for vivado-mcp-unified.

Environment variables:

    VMCPU_HOST              host for TCP connections to the TCL plugin (default 127.0.0.1)
    VMCPU_BASE_PORT         first port of the pool (default 7654)
    VMCPU_PORT_POOL_SIZE    number of ports to probe/allocate (default 10)
    VMCPU_LOGLEVEL          Python-side log level (default INFO)
    VMCPU_VIVADO            explicit path to the vivado executable (skips discovery)
    VMCPU_HOME              state directory (default ~/.vivado-mcp-unified)
    VMCPU_UART_BAUD         default UART baudrate (default 115200)
    VMCPU_UART_TIMEOUT      default UART read timeout, seconds (default 1.0)
    VMCPU_UART_MAX_READ     max bytes returned by a single uart_read (default 65536)

The TCL plugin itself reads VMCP_PORT / VMCP_HOST / VMCP_LOGFILE / VMCP_LOGLEVEL;
those are set per spawned child process by the session layer.
"""

from __future__ import annotations

import os
import zlib
from pathlib import Path

HOST: str = os.environ.get("VMCPU_HOST", "127.0.0.1")
BASE_PORT: int = int(os.environ.get("VMCPU_BASE_PORT", "7654"))
PORT_POOL_SIZE: int = int(os.environ.get("VMCPU_PORT_POOL_SIZE", "10"))
LOG_LEVEL: str = os.environ.get("VMCPU_LOGLEVEL", "INFO").upper()
VIVADO_OVERRIDE: str = os.environ.get("VMCPU_VIVADO", "")

# -----------------------------------------------------------------------------
# UART (pyserial layer, independent from Vivado sessions)
# -----------------------------------------------------------------------------
UART_DEFAULT_BAUD: int = int(os.environ.get("VMCPU_UART_BAUD", "115200"))
UART_DEFAULT_TIMEOUT: float = float(os.environ.get("VMCPU_UART_TIMEOUT", "1.0"))
UART_MAX_READ_BYTES: int = int(os.environ.get("VMCPU_UART_MAX_READ", "65536"))


def port_pool() -> list[int]:
    """Ports where a plugin may be listening (attach probe / spawn allocation)."""
    return list(range(BASE_PORT, BASE_PORT + PORT_POOL_SIZE))


def home_dir() -> Path:
    """State directory: installed plugin copy, session workdirs, logs."""
    override = os.environ.get("VMCPU_HOME")
    path = Path(override) if override else Path.home() / ".vivado-mcp-unified"
    return path


def sessions_dir() -> Path:
    return home_dir() / "sessions"


def reports_dir(session_id: str) -> Path:
    """Where report tools dump full reports for paginated reading."""
    return home_dir() / "reports" / session_id


def bundled_tcl_dir() -> Path:
    """The TCL plugin shipped inside this package."""
    return Path(__file__).resolve().parent / "tcl"


def tcl_fingerprint(directory: Path) -> str:
    """CRC32 fingerprint of all .tcl files under `directory` (depth <= 2).

    Chained over sorted relative paths + file contents. Must stay
    byte-identical to ::vmcp::server::fingerprint in vivado_server.tcl —
    the pair is what lets get_version detect a stale plugin inside Vivado.
    """
    root = Path(directory).resolve()
    rels = sorted(
        p.relative_to(root).as_posix()
        for pat in ("*.tcl", "*/*.tcl", "*/*/*.tcl")
        for p in root.glob(pat)
        if p.is_file()
    )
    crc = 0
    for rel in rels:
        crc = zlib.crc32(rel.encode("utf-8"), crc)
        crc = zlib.crc32((root / rel).read_bytes(), crc)
    return f"{crc & 0xFFFFFFFF:08x}"


# -----------------------------------------------------------------------------
# Probe / connection timing
# -----------------------------------------------------------------------------
PROBE_TIMEOUT: float = 1.0          # single-port liveness probe (real ping request)
ATTACH_CONNECT_TIMEOUT: float = 10.0
SPAWN_READY_TIMEOUT_GUI: float = 240.0     # GUI can take minutes on first start
SPAWN_READY_TIMEOUT_HEADLESS: float = 120.0
SPAWN_POLL_INTERVAL: float = 1.0

# -----------------------------------------------------------------------------
# Per-command timeouts, seconds. Anything not listed uses "default".
# -----------------------------------------------------------------------------
COMMAND_TIMEOUTS: dict[str, float] = {
    "default": 30.0,
    "ping": 5.0,
    "get_version": 10.0,
    "run_tcl": 600.0,
    "reload_plugin": 30.0,
    # Project ops: open/create can index a large project.
    "open_project": 300.0,
    "create_project": 300.0,
    "close_project": 60.0,
    "add_sources": 120.0,
    "read_xdc": 60.0,
    "write_xdc": 120.0,
    "write_checkpoint": 600.0,
    "open_checkpoint": 600.0,
    "open_run": 600.0,
    "close_design": 60.0,
    "current_design": 30.0,
    # Reports: slow path may open a design (open_run of a large impl).
    "get_timing_summary": 300.0,
    "get_timing_paths": 300.0,
    "get_utilization": 300.0,
    "get_drc": 600.0,
    "get_power_report": 600.0,
    "get_cdc_report": 600.0,
    "get_methodology_violations": 600.0,
    "get_io_report": 300.0,
    "get_fanout_report": 300.0,
    "get_messages": 60.0,
    # Netlist queries may open_run synth_1 first.
    "get_cells": 300.0,
    "get_nets": 300.0,
    "get_ports": 300.0,
    "get_clocks": 300.0,
    "get_design_hierarchy": 300.0,
    # Simulation: launch compiles+elaborates; run advances sim time.
    "launch_simulation": 900.0,
    "run_simulation": 600.0,
    "step_simulation": 600.0,
    "restart_simulation": 120.0,
    "close_simulation": 60.0,
    "get_signal_values": 600.0,
    # Constraints: applied to an already-open design; object queries are cheap
    # but get_clocks/get_ports on a huge netlist can take a moment.
    "create_clock": 60.0,
    "create_generated_clock": 60.0,
    "set_input_delay": 60.0,
    "set_output_delay": 60.0,
    "set_false_path": 60.0,
    "set_multicycle_path": 60.0,
    "set_clock_groups": 60.0,
    "report_exceptions": 300.0,
    # Hardware Manager: JTAG ops; program_device streams the whole bitstream.
    "connect_hw": 60.0,
    "disconnect_hw": 30.0,
    "get_hw_info": 60.0,
    "program_device": 600.0,
    "list_hw_probes": 30.0,
    "set_ila_trigger": 30.0,
    "arm_ila": 60.0,
    "wait_ila": 60.0,  # the tool overrides this with the caller's timeout + margin
    "read_ila_data": 300.0,
    "get_vio": 30.0,
    "set_vio": 30.0,
    "list_hw_axis": 30.0,
    "axi_read": 60.0,
    "axi_write": 60.0,
}


def timeout_for(command: str) -> float:
    return COMMAND_TIMEOUTS.get(command, COMMAND_TIMEOUTS["default"])
