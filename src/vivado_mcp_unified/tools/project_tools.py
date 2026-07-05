"""Project management tools: open/create/close, sources, constraints, checkpoints."""

from __future__ import annotations

from ..session.manager import SessionManager
from .common import ok, tool_errors


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def open_project(
        path: str,
        read_only: bool = False,
        force: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Open a Vivado project (.xpr file). Requires an active session.

        Returns project info: name, part, top module and the list of runs with
        their status — use that to decide the next step (e.g. synthesis needed
        or bitstream already available).

        If a DIFFERENT project is already open, this fails unless force=true
        (force closes the current project, discarding unsaved changes).
        Opening the same project again is harmless.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "open_project", {"path": path, "read_only": read_only, "force": force})
        return ok(data, hint=_runs_hint(data))

    @mcp.tool()
    @tool_errors
    async def create_project(
        name: str,
        directory: str,
        part: str | None = None,
        force: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Create a new Vivado project.

        Typical flow after this: add_sources -> set_top -> add_constraints ->
        run_synthesis. part is e.g. 'xc7a35tcpg236-1'; omit to use Vivado's
        default (set it later via run_tcl `set_property part ...` if needed).
        force=true overwrites an existing project in the same location and
        closes any currently open project.
        """
        session = manager.get(session_id)
        params: dict = {"name": name, "directory": directory, "force": force}
        if part:
            params["part"] = part
        data = await session.send_command("create_project", params)
        return ok(data, hint="Project created and opened. Next: add_sources, then set_top.")

    @mcp.tool()
    @tool_errors
    async def close_project(session_id: str | None = None) -> str:
        """Close the currently open project. The Vivado session stays alive.

        Unsaved changes are not saved automatically; if in doubt, first
        run_tcl `save_project_as` or write_checkpoint.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("close_project", {}))

    @mcp.tool()
    @tool_errors
    async def get_project_info(session_id: str | None = None) -> str:
        """Get info about the open project: name, part, top, runs with status.

        Cheap and instant — call this first when unsure of the project state
        (which runs exist, whether synthesis/implementation is complete).
        """
        session = manager.get(session_id)
        data = await session.send_command("get_project_info", {})
        return ok(data, hint=_runs_hint(data))

    @mcp.tool()
    @tool_errors
    async def add_sources(
        files: list[str],
        fileset: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Add HDL source files (.v/.sv/.vhd), sim sources or .mem/.coe to the project.

        Files are added with absolute paths (not copied into the project).
        Compile order is updated automatically and the detected top module is
        returned. For constraint (.xdc) files use add_constraints instead.
        Default fileset is the current source fileset (sources_1); pass
        fileset='sim_1' for simulation-only sources.
        """
        session = manager.get(session_id)
        params: dict = {"files": files}
        if fileset:
            params["fileset"] = fileset
        data = await session.send_command("add_sources", params)
        return ok(data, hint="If the auto-detected top is wrong, call set_top.")

    @mcp.tool()
    @tool_errors
    async def add_constraints(
        path: str,
        fileset: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Add an XDC constraint file to the project (default fileset constrs_1).

        The file is referenced, not copied. To inspect or modify constraints
        already in the design, use write_xdc / the constraint tools; to check
        what the file contributed, run get_timing_summary after synthesis.
        """
        session = manager.get(session_id)
        params: dict = {"path": path}
        if fileset:
            params["fileset"] = fileset
        return ok(await session.send_command("read_xdc", params))

    @mcp.tool()
    @tool_errors
    async def set_top(
        top: str,
        fileset: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Set the top module of the project (or of a given fileset).

        Needed when auto-detection after add_sources picked the wrong module,
        or for sim_1 to select the testbench top.
        """
        session = manager.get(session_id)
        params: dict = {"top": top}
        if fileset:
            params["fileset"] = fileset
        return ok(await session.send_command("set_top", params))

    @mcp.tool()
    @tool_errors
    async def write_checkpoint(path: str, session_id: str | None = None) -> str:
        """Save the current design state to a .dcp checkpoint file (overwrites).

        Requires an open design (after open_run / synthesis). Use before risky
        experiments so the state can be restored with open_checkpoint.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("write_checkpoint", {"path": path}))

    @mcp.tool()
    @tool_errors
    async def open_checkpoint(path: str, session_id: str | None = None) -> str:
        """Open a .dcp design checkpoint (standalone, outside project flow).

        After this, report and netlist tools operate on the checkpoint design.
        Note: this is not the same as opening a project; runs are unavailable.
        """
        session = manager.get(session_id)
        return ok(await session.send_command("open_checkpoint", {"path": path}))

    @mcp.tool()
    @tool_errors
    async def write_xdc(
        path: str,
        constraints_only: bool = False,
        session_id: str | None = None,
    ) -> str:
        """Export the design's current constraints to an .xdc file (overwrites).

        Useful to see the effective constraints (including those set via
        constraint tools this session) or to snapshot before editing.
        Requires an open design. constraints_only=true limits output to pure
        constraints (no misc commands).
        """
        session = manager.get(session_id)
        return ok(await session.send_command(
            "write_xdc", {"path": path, "constraints_only": constraints_only}))


def _runs_hint(data: dict) -> str | None:
    runs = data.get("runs") or []
    for r in runs:
        status = str(r.get("status", ""))
        if "Not started" in status and r.get("name", "").startswith("synth"):
            return "Synthesis has not run yet: run_synthesis is the typical next step."
        if "ERROR" in status.upper() or "Failed" in status:
            return f"Run {r.get('name')} is in state '{status}': check get_messages(severity='ERROR')."
    return None
