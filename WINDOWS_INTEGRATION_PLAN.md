# Windows integration plan

The architecture is already OS-portable: Python MCP talks NDJSON over TCP to
a Tcl plugin inside Vivado (`socket -server` on `127.0.0.1`). JTAG goes through
Hardware Manager / `hw_server`, not through `/dev/ttyUSB*` or udev. **FTDI does
not need to be unbound on Windows** — Cable Drivers (WinUSB/D2XX) give channel A
to Vivado; a dual-UART EEPROM still exposes channel B as `COMx`.

This file is the punch list. Do not treat Linux live-test notes (udev, ftdi_sio
unbind, `vivado` without `.bat`) as Windows prerequisites.

## What already works

| Area | Status |
|---|---|
| Attach (`vivado-mcp-unified install` → `%APPDATA%\Xilinx\Vivado\Vivado_init.tcl`) | Paths are Windows-aware in `discovery.vivado_init_tcl_path()` |
| Plugin load via `source {C:/.../vivado_server.tcl}` | `.as_posix()` avoids Tcl backslash escapes |
| State dir `~\.vivado-mcp-unified` | `Path.home()` → `C:\Users\<user>\...` |
| Offline parsers, xsim log tailing from disk | `pathlib` |
| UART via pyserial | Accepts `COM3`; `list_serial_ports` uses `comports()` |
| Hardware Tcl (`connect_hw`, program, ILA/VIO) | Vivado Tcl API, no sysfs |
| Unit tests (`pytest`) | No Vivado required |

## Must-fix before spawn modes (`gui` / `headless`)

### 1. Launching `vivado.bat` (blocker)

`session.py` uses `asyncio.create_subprocess_exec(exe, ...)`. Discovery returns
`vivado.bat`. **`CreateProcess` cannot run `.bat`** → typically WinError 193.

Fix (pick one, prefer A):

- **A.** Prefix `cmd.exe /c` when `exe` ends with `.bat`/`.cmd`.
- **B.** Resolve `bin/unwrapped/win64.o/vivado.exe` but only after `settings64.bat`
  env (PATH/DLL). More fragile than A.

Keep using the `.bat` so `XILINX_VIVADO` / PATH match a normal GUI launch.

### 2. `start_new_session=True`

POSIX-only (`setsid`). On Windows it is ignored. If Cursor kills the MCP job,
a spawned Vivado may die with the process tree.

Fix: on `win32` pass `creationflags=subprocess.CREATE_NEW_PROCESS_GROUP`
(and `CREATE_BREAKAWAY_FROM_JOB` if the MCP runs inside a Job Object). Attach
mode is unaffected.

### 3. Discovery roots

Today: `C:/Xilinx/Vivado/<ver>`, `C:/AMD/Vivado/<ver>`, PATH, `VMCPU_VIVADO`.

AMD 2024.x+ unified installer often uses Linux-like:

- `C:/Xilinx/<ver>/Vivado/bin/vivado.bat`
- `C:/AMD/<ver>/Vivado/bin/vivado.bat`

Scan those too. Custom drive → `VMCPU_VIVADO` remains the override.
`doctor` / `list_vivado_installs` is the first live check.

## Should-fix (UX / docs, not transport)

- `list_serial_ports` hint mentions **udev** — on Windows talk about the COM
  driver (CH340/CP210x/FTDI VCP), not udev.
- README MCP snippet uses `.venv/bin/vivado-mcp-unified` — document
  `.venv\Scripts\vivado-mcp-unified.exe`.
- `Vivado_init.tcl` is written UTF-8. ASCII paths are fine; a non-ASCII
  username can make Tcl read the init file as the ANSI code page. If `source`
  fails, rewrite the block with a short `C:/Users/...` 8.3 path or UTF-8 BOM
  only after reproducing.
- First Tcl listen on 127.0.0.1 rarely trips Defender Firewall; if it does,
  allow loopback for Vivado.

## Do not port from Linux

- No udev rule, no `ftdi_sio` unbind, no chmod on `/dev/ttyUSB*`.
- `connect_hw` without a cable → `NO_HW_TARGET` is expected. Board is not
  required to prove MCP + synth + xsim.
- Do not copy the `FPGA/` tree or `tests/PCILEECH_ENIGMA_X1/` into git
  (both gitignored). They explode the working-tree diff.

## Git / working tree (Windows clone)

- `core.filemode` must be **false** locally. Files were committed as `100755`;
  Windows checkouts are `100644`, which looks like thousands of fake edits.
- `tests/07_PWM/{*.cache,*.runs,*.sim,*.hw}` are **still tracked** in history.
  Ignore rules do not hide already-tracked files. A later cleanup commit can
  `git rm -r --cached` those dirs; do not mix that with feature work.
- This clone had a nested duplicate at `FPGA/MCPs/vivado-mcp-unified` (same
  commit `a85d4dd`). Deleted; `FPGA/` is gitignored.

## Suggested sequence (no board)

1. `uv venv` + `uv pip install -e ".[dev]"` + `pytest -q`
2. `vivado-mcp-unified doctor` — finds `vivado.bat`
3. `vivado-mcp-unified install` — block in `%APPDATA%\Xilinx\Vivado\Vivado_init.tcl`
4. **Attach:** start Vivado GUI yourself, `start_session(mode=attach)`
5. Implement spawn `.bat` + process-group flags; then `mode=gui` / `headless`
6. `open_project` / synth / xsim on `tests/07_PWM` or `tests/13_FIFO_ILA_UART_XSIM`
7. UART: `list_serial_ports` (COM names) without a board is enough
8. `connect_hw` only when a cable is present

## Implementation notes (when coding spawn)

- Always pass Tcl paths as POSIX (`Path.as_posix()`), including `-source` and
  `-log`. Spaces: already wrapped in `{...}` in the generated wrapper.
- Default client host stays `127.0.0.1` (not `localhost`) so Windows does not
  connect via IPv6 while Tcl bound IPv4.
- After Tcl/plugin edits: `vivado-mcp-unified install`; handler hot-reload
  still works, bootstrap/protocol still needs a Vivado restart.
