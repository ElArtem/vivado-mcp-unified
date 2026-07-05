"""Session / infrastructure tools (stage 1): lifecycle + run_tcl escape hatch."""

from __future__ import annotations

from .. import __version__, config
from ..session.discovery import find_vivado_installs
from ..session.installer import installed_tcl_dir
from ..session.manager import SessionManager
from ..transport.exceptions import VivadoRemoteError
from .common import fail, ok, tool_errors

_MAX_TCL_OUTPUT = 16_000  # chars; larger output is truncated head+tail


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def list_vivado_installs() -> str:
        """List Vivado installations found on this machine.

        Use before start_session(mode='gui'|'headless') if you need to pick a
        specific version; otherwise start_session picks the best one itself.
        Returns version, executable path and how it was found (env/path/scan).
        """
        installs = [i.as_dict() for i in find_vivado_installs()]
        hint = None if installs else (
            "No Vivado found. Set VMCPU_VIVADO to the vivado executable, or pass "
            "vivado_path to start_session."
        )
        return ok({"installs": installs}, hint)

    @mcp.tool()
    @tool_errors
    async def start_session(
        mode: str = "attach",
        session_id: str | None = None,
        vivado_path: str | None = None,
        port: int | None = None,
    ) -> str:
        """Connect to Vivado. Call this once before any other Vivado tool.

        Modes:
          - 'attach' (default): connect to an already-running Vivado that has the
            vmcp plugin loaded (user ran `vivado-mcp-unified install` earlier).
            Scans the port pool automatically; pass port to target a specific one.
          - 'gui': launch a new visible Vivado GUI as a child process. Slower to
            start (up to a few minutes) but the user can watch what happens.
          - 'headless': launch `vivado -mode batch` as a child process. Best for
            fully automatic flows; nothing is shown on screen.

        The new session becomes the current one; other tools use it when
        session_id is omitted. vivado_path is only needed for spawn modes when
        auto-discovery picks the wrong install.
        """
        session = await manager.start_session(
            mode=mode, session_id=session_id,  # type: ignore[arg-type]
            vivado_path=vivado_path, port=port,
        )
        return ok(
            session.status_dict(),
            hint="Session ready. Next: open_project (or create_project), then "
                 "flow tools (run_synthesis, ...). run_tcl covers anything "
                 "without a dedicated tool.",
        )

    @mcp.tool()
    @tool_errors
    async def stop_session(session_id: str | None = None) -> str:
        """Stop a session (current one if session_id omitted).

        For 'gui'/'headless' sessions this also exits the Vivado child process
        (unsaved project changes are lost). For 'attach' sessions it only
        disconnects; the user's Vivado keeps running.
        """
        return ok(await manager.stop_session(session_id))

    @mcp.tool()
    @tool_errors
    async def list_sessions() -> str:
        """List managed sessions and externally attachable Vivado instances.

        'external_attachable' entries are running Vivados with the plugin
        loaded that no session is connected to yet — use
        start_session(mode='attach', port=...) to connect to one.
        """
        return ok(await manager.list_sessions())

    @mcp.tool()
    @tool_errors
    async def session_status(session_id: str | None = None) -> str:
        """Health-check a session with a real ping round-trip.

        Use when a command failed or timed out to distinguish 'Vivado busy'
        from 'Vivado gone'. state='dead' means reconnect or start a new session.
        """
        session = manager.get(session_id)
        health = await session.health_check()
        status = session.status_dict()
        status["health"] = health
        hint = None
        if health.get("ping") != "ok":
            hint = ("Session is not responding. If it was spawned, stop_session and "
                    "start a fresh one; if attached, check the user's Vivado.")
        return ok(status, hint)

    @mcp.tool()
    @tool_errors
    async def run_tcl(
        tcl: str,
        session_id: str | None = None,
        timeout_sec: float = 600.0,
    ) -> str:
        """Execute a raw Vivado TCL command/script and return its output.

        Escape hatch: prefer a dedicated tool when one exists (it returns
        structured data and handles errors better). Use run_tcl for everything
        that has no dedicated tool yet.

        Notes:
          - State persists between calls (open project, variables, ...).
          - Long-running commands: raise timeout_sec accordingly; on TIMEOUT the
            command may still be running inside Vivado - check before resending.
          - Output larger than ~16 KB is truncated (head and tail kept).
          - Do not call `exit`/`quit` here; use stop_session instead.
        """
        stripped = tcl.strip().lower()
        if stripped in ("exit", "quit") or stripped.startswith(("exit ", "quit ")):
            return fail(
                "REFUSED", "run_tcl refuses bare exit/quit: it would kill the Vivado session.",
                hint="Use stop_session to shut a session down cleanly.",
            )
        session = manager.get(session_id)
        data = await session.send_command("run_tcl", {"expr": tcl}, timeout=timeout_sec)
        result = data.get("result", data)
        if isinstance(result, str) and len(result) > _MAX_TCL_OUTPUT:
            keep = _MAX_TCL_OUTPUT // 2
            omitted = len(result) - 2 * keep
            result = (result[:keep] + f"\n... [{omitted} chars truncated] ...\n"
                      + result[-keep:])
            return ok({"result": result, "truncated": True},
                      hint="Output was truncated. Narrow the query (e.g. -limit, "
                           "llength, or write to a file and read selectively).")
        return ok({"result": result})

    @mcp.tool()
    @tool_errors
    async def get_recent_events(
        limit: int = 20,
        session_id: str | None = None,
    ) -> str:
        """Get recent push events from Vivado (run_complete, run_failed, ...).

        Cheap local read (no round-trip to Vivado). Useful to catch a run
        finishing between get_run_status polls. Newest events last; each has
        ts (unix time), event name and data.
        """
        session = manager.get(session_id)
        events = list(session.events)[-limit:]
        return ok({"count": len(events), "events": events})

    @mcp.tool()
    @tool_errors
    async def get_version(session_id: str | None = None) -> str:
        """Report MCP server / plugin versions and whether the loaded plugin is stale.

        Compares three CRC32 fingerprints of the plugin's .tcl sources:
          - bundled: what ships inside this Python package (ground truth);
          - installed: the copy in ~/.vivado-mcp-unified used by attach mode
            (mismatch => rerun `vivado-mcp-unified install`);
          - loaded: what the connected Vivado actually sourced into memory
            (mismatch => reload_plugin for handler edits, or restart Vivado).

        Works without a session too (then reports only server-side info).
        Use before testing against a real Vivado to know if a reinstall or
        restart is needed.
        """
        bundled_dir = config.bundled_tcl_dir()
        bundled_crc = config.tcl_fingerprint(bundled_dir)
        data: dict = {
            "server": {
                "version": __version__,
                "bundled_tcl_dir": str(bundled_dir),
                "bundled_tcl_crc": bundled_crc,
            }
        }
        hints: list[str] = []

        inst_dir = installed_tcl_dir()
        if inst_dir.is_dir():
            inst_crc = config.tcl_fingerprint(inst_dir)
            data["installed_plugin"] = {
                "dir": str(inst_dir),
                "crc": inst_crc,
                "matches_bundled": inst_crc == bundled_crc,
            }
            if inst_crc != bundled_crc:
                hints.append("Installed plugin copy (attach mode) is outdated: "
                             "rerun `vivado-mcp-unified install`.")
        else:
            data["installed_plugin"] = None

        try:
            session = manager.get(session_id)
        except Exception:
            session = None
        if session is None:
            data["loaded_plugin"] = None
            hints.append("No active session - loaded plugin not checked. "
                         "start_session first for the full picture.")
        else:
            try:
                pdata = await session.send_command(
                    "get_version", {}, timeout=config.timeout_for("get_version"))
                pdata["crc_matches_bundled"] = (
                    pdata.get("loaded_crc") == bundled_crc)
                data["loaded_plugin"] = pdata
                if not pdata["crc_matches_bundled"]:
                    hints.append(
                        "Plugin loaded in Vivado differs from bundled sources. "
                        "reload_plugin refreshes handlers/*; changes in "
                        "lib/server/vivado_server.tcl need a Vivado restart "
                        "(attach mode: reinstall first).")
            except VivadoRemoteError as exc:
                if exc.code == "UNKNOWN_COMMAND":
                    data["loaded_plugin"] = {
                        "error": "UNKNOWN_COMMAND",
                        "crc_matches_bundled": False,
                    }
                    hints.append(
                        "Plugin predates get_version - definitely outdated: "
                        "rerun `vivado-mcp-unified install` and restart Vivado "
                        "(or try reload_plugin).")
                else:
                    raise
        return ok(data, hint=" ".join(hints) or None)

    @mcp.tool()
    @tool_errors
    async def reload_plugin(session_id: str | None = None) -> str:
        """Hot-reload the TCL plugin handlers inside Vivado (development aid).

        Only needed after editing the plugin's .tcl files; normal use never
        requires this.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "reload_plugin", {}, timeout=config.timeout_for("reload_plugin"))
        return ok(data)
