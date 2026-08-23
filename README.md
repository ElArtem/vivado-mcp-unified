# vivado-mcp-unified

Unified [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server for AMD/Xilinx Vivado — tools for LLM-driven FPGA design, verification, and debug.

Connect Cursor, Claude Code, or any MCP client over stdio; control Vivado through a TCP TCL plugin loaded inside a live Vivado process, with structured responses sized for agent context windows.

## Credits and lineage

This project is a **consolidation and rewrite**, not a fork of a single upstream repo. It merges the strongest ideas (and selected code) from four open-source Vivado MCP servers that were evaluated side by side during development. The local comparison notes live under `FPGA/MCPs/` (gitignored workspace dump, not shipped with the package).

| Upstream project | Repository | License | What we took |
|---|---|---|---|
| **vivado-mcp-server** | [newtonsart/vivado-mcp-server](https://github.com/newtonsart/vivado-mcp-server) | MIT | **Primary transport foundation**: modular TCL plugin (`src/vivado_mcp_unified/tcl/`), NDJSON-over-TCP protocol, Python `transport/` client, project/flow/report/netlist handlers, timing **constraints** tools, **JTAG / ILA / VIO / AXI** hardware tools, async run polling with push events, plugin hot-reload |
| **vivado-mcp** | [mapleleavessssssss-wq/vivado-mcp](https://github.com/mapleleavessssssss-wq/vivado-mcp) | Apache-2.0 | **SessionManager** design (attach / spawn-gui / spawn-headless, named sessions, port probing with token handshake), entire offline **`analysis/`** layer (18 modules: XPR/bit/LTX/XCI/report parsers, XDC lint/auto-fix, warning classification, suggestion engine), diagnostic tools (`get_critical_warnings`, `check_bitstream_readiness`, `get_next_suggestion`, …), large-report spilling to disk |
| **vivado_mcp** | [coreyhahn/vivado_mcp](https://github.com/coreyhahn/vivado_mcp) | MIT | **xsim simulation** tool surface (14 tools), paginated report reading (`read_report_section`), structured timing-path parsing patterns, session health-check ideas — reimplemented on top of the TCL plugin instead of pexpect |
| **mcp-for-vivado** | [lzw12123/mcp-for-vivado](https://github.com/lzw12123/mcp-for-vivado) | *(no license file in upstream)* | **Ideas only** (no code ported): Vivado install discovery, workflow event stream concepts, confirmation gates for destructive steps. Its Windows-first workflow orchestration layer was intentionally **not** merged |

**Original to vivado-mcp-unified:** unified SessionManager wiring, response envelope (`{ok, data, hint}`), context budget enforcement (~10 KB inline cap), plugin fingerprint/version checks, UART tools over pyserial (6 tools), bug fixes found during live Vivado 2025.x testing, and the single-server tool curation (a packed surface vs. 500+ thin Tcl wrappers elsewhere).

If you use or redistribute the `analysis/` package, retain the Apache-2.0 attribution for the mapleleaves-derived modules. See [NOTICES.md](NOTICES.md).

## Features

- **Three session modes**: attach to an open Vivado GUI, spawn a visible GUI, or spawn a headless batch session
- **Live Vivado control** via an in-process TCL plugin (no pexpect prompt parsing)
- **Async long runs**: synthesis / implementation / bitstream start immediately; poll with `get_run_status` / `wait_on_run`
- **Context-safe reports**: large output goes to `~/.vivado-mcp-unified/reports/`; read slices with `read_report_section`
- **Offline analysis**: parse `.xpr`, bitstream headers, ILA `.ltx`, saved reports — no Vivado required
- **Hardware debug**: program FPGA, arm/wait/read ILA, drive VIO, JTAG-to-AXI peek/poke
- **UART bridge**: named USB-serial connections independent of Vivado (AT commands, firmware bring-up)
- **491 pytest tests** including 390+ ported parser fixtures

## Architecture

```
LLM client (stdio MCP)
   │
Python MCP server (FastMCP)
   ├── SessionManager ── attach / spawn-gui / spawn-headless
   │        │ NDJSON over TCP (localhost, port pool 7654..7663)
   │        ▼
   │   TCL plugin inside Vivado (modular handlers, hot-reload, push events)
   ├── SerialManager ── named UART connections (pyserial), independent of Vivado
   └── analysis/ ── offline report & project parsers (no Vivado)
```

### Session modes

| Mode | Behavior |
|---|---|
| `attach` | Connect to Vivado already running; plugin auto-loads via `Vivado_init.tcl` after `vivado-mcp-unified install` |
| `gui` | MCP spawns `vivado -mode gui` — you can watch what the agent does |
| `headless` | MCP spawns `vivado -mode batch` + keepalive — fully unattended / CI-friendly |

## Requirements

- Python **3.10+**
- AMD/Xilinx **Vivado** (tested with 2025.2; 2023.2+ expected to work)
- MCP client: [Cursor](https://cursor.com), Claude Code, Claude Desktop, etc.
- Optional: **iverilog** or **verilator** for `verilog_compile_check`
- Optional: USB-UART cable + **pyserial** (included) for UART tools

## Installation

```bash
git clone <repository-url>
cd vivado-mcp-unified

python -m venv .venv
# Linux / macOS:
.venv/bin/pip install -e .
# Windows:
.venv\Scripts\pip install -e .

# One-time: register the TCL plugin for attach mode
vivado-mcp-unified install

# Sanity check
vivado-mcp-unified doctor
```

With [uv](https://github.com/astral-sh/uv):

```bash
uv venv && uv pip install -e .
vivado-mcp-unified install && vivado-mcp-unified doctor
```

### MCP client configuration

**Linux / macOS** — add to Cursor/Claude MCP settings (`mcp.json`):

```json
{
  "mcpServers": {
    "vivado-mcp-unified": {
      "command": "/path/to/vivado-mcp-unified/.venv/bin/vivado-mcp-unified",
      "args": ["serve"]
    }
  }
}
```

**Windows**:

```json
{
  "mcpServers": {
    "vivado-mcp-unified": {
      "command": "C:\\path\\to\\vivado-mcp-unified\\.venv\\Scripts\\vivado-mcp-unified.exe",
      "args": ["serve"]
    }
  }
}
```

Optional: set `VMCPU_VIVADO` to the full path of `vivado` / `vivado.bat` if auto-discovery fails.

### Platform notes

- **Windows**: USB-UART appears as `COMx` (CH340 / CP210x / FTDI VCP). No udev rules needed. `connect_hw` without a cable returns `NO_HW_TARGET` — expected; board hardware is not required to verify MCP, synthesis, or xsim.
- **Linux**: USB-UART may need a udev rule with `TAG+="uaccess"` for non-root access. JTAG uses Vivado Hardware Manager / `hw_server`, not serial.

## Quick start (agent workflow)

1. `start_session` — `attach` if Vivado is already open, else `gui` or `headless`
2. `open_project` — path to `.xpr`
3. `run_synthesis` → `wait_on_run` → `get_timing_summary`
4. `run_implementation` → `wait_on_run` → `check_bitstream_readiness` → `generate_bitstream`
5. Optional: `launch_simulation` → `run_simulation` → read `$display` tail from `simulate.log`
6. Optional: `connect_hw` → `program_device` → `arm_ila` → `wait_ila` → `read_ila_data`
7. `stop_session` — spawn sessions are terminated; attach sessions are left running

Every tool returns `{ok, data, hint}`; follow `hint` for the suggested next step.

## Tools

### Session and infrastructure (9)

`start_session`, `stop_session`, `list_sessions`, `session_status`, `list_vivado_installs`, `get_recent_events`, `run_tcl` (escape hatch), `reload_plugin`, `get_version` (CRC32 fingerprint of bundled / installed / loaded plugin)

### Project (9)

`open_project`, `create_project`, `close_project`, `get_project_info`, `add_sources`, `add_constraints`, `set_top`, `manage_checkpoints` (list/clean offline; write/open/open_run/close with a session), `write_xdc`

### Flow / runs (9)

Async model — launch returns immediately, poll status: `run_synthesis`, `run_implementation`, `generate_bitstream`, `get_run_status`, `wait_on_run`, `reset_run`, `list_strategies`, `set_run_strategy`, `get_run_stats`

### Reports (11)

`get_timing_summary`, `get_timing_paths`, `get_utilization`, `get_messages`, `read_report_section` (line range / regex on spilled files), `get_drc`, `get_power_report`, `get_cdc_report`, `get_methodology_violations`, `get_io_report`, `get_fanout_report`

Large reports are written under `~/.vivado-mcp-unified/reports/<session>/`.

### Netlist (5)

`get_cells`, `get_nets`, `get_ports`, `get_clocks`, `get_design_hierarchy` — all support `pattern` / `limit` pagination

### Simulation / xsim (14)

`launch_simulation`, `run_simulation`, `step_simulation`, `restart_simulation`, `close_simulation`, `get_simulation_time`, `get_signal_value`, `get_signal_values`, `add_signals_to_wave`, `get_simulation_objects`, `get_scopes`, `set_simulation_top`, `add_breakpoint`, `remove_breakpoints`

xsim commands are synchronous — advance time in bounded steps; use `time='all'` only for testbenches that call `$finish`. `$display` output is returned via the tail of `simulate.log`.

### Diagnostics (7)

`get_critical_warnings` (message-ID classification + advice, snapshot diff via `compare_with_last`), `check_bitstream_readiness`, `analyze_timing_failure` (CDC / IO_UNREGISTERED / HIGH_FANOUT / LONG_COMBO patterns), `get_next_suggestion`, `get_pre_commit_summary`, `inspect_ip_params`, `get_ip_status`

### XDC (3)

`xdc_lint` (static analysis: pin conflicts, missing IOSTANDARD, clocks without period), `xdc_auto_fix` (dry-run by default, `.bak` on write), `verify_io_placement` (XDC vs `report_io`)

### Offline — no Vivado (7)

`parse_xpr`, `parse_bit_header`, `parse_ltx`, `parse_report_file`, `compare_xci`, `verilog_compile_check`, `manage_project_files` (copy / move / rename; no delete)

### Constraints (8)

Applied to the open in-memory design; persist with `write_xdc` + re-run flow: `create_clock`, `create_generated_clock`, `set_input_delay`, `set_output_delay`, `set_false_path`, `set_multicycle_path`, `set_clock_groups`, `report_exceptions`

`from_` / `to` / `through` accept simple names or patterns (`clk_a`, `sync0_reg*`) — not Tcl expressions; `[get_clocks ...]` does not work through these wrappers.

### Hardware / JTAG (12)

Requires `hw_server` (typically `localhost:3121`): `connect_hw`, `disconnect_hw`, `get_hw_info`, `program_device`, `list_hw_probes`, `arm_ila`, `wait_ila`, `read_ila_data`, `get_vio`, `set_vio`, `axi_read`, `axi_write`

### Hardware / UART (6)

Separate USB-UART cable via pyserial; no `hw_server` or Vivado session required: `list_serial_ports`, `uart_open`, `uart_close`, `uart_write`, `uart_read`, `uart_send_and_expect`

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `VMCPU_HOST` | `127.0.0.1` | TCP host for the Vivado plugin |
| `VMCPU_BASE_PORT` | `7654` | First port in the probe/spawn pool |
| `VMCPU_PORT_POOL_SIZE` | `10` | Pool size (`7654..7663` by default) |
| `VMCPU_VIVADO` | — | Explicit path to `vivado` / `vivado.bat` |
| `VMCPU_HOME` | `~/.vivado-mcp-unified` | State dir (installed plugin, session logs, reports) |
| `VMCPU_LOGLEVEL` | `INFO` | Python-side log level |
| `VMCPU_UART_BAUD` | `115200` | Default baud for `uart_open` |
| `VMCPU_UART_TIMEOUT` | `1.0` | Default UART read timeout (seconds) |
| `VMCPU_UART_MAX_READ` | `65536` | Max bytes per `uart_read` / `uart_send_and_expect` |

## Development

```bash
pip install -e '.[dev]'

# Linux / macOS:
.venv/bin/python -m pytest -q
.venv/bin/ruff check src tests

# Windows:
.venv\Scripts\python -m pytest -q
.venv\Scripts\ruff check src tests
```

After editing `tcl/`:

```bash
vivado-mcp-unified install    # copy plugin to ~/.vivado-mcp-unified/tcl/
# In a live session, handler changes can also be hot-reloaded:
# reload_plugin  (bootstrap/protocol changes still need a Vivado restart)
```

## License

MIT License — see [LICENSE](LICENSE).

Portions of `src/vivado_mcp_unified/analysis/` are derived from [mapleleavessssssss-wq/vivado-mcp](https://github.com/mapleleavessssssss-wq/vivado-mcp) (Apache-2.0). See [NOTICES.md](NOTICES.md).

TCL plugin and Python transport are derived from [newtonsart/vivado-mcp-server](https://github.com/newtonsart/vivado-mcp-server) (MIT).
