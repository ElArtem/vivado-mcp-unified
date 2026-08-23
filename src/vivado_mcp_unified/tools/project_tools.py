"""Project management tools: open/create/close, sources, constraints, checkpoints."""

from __future__ import annotations

from ..session.manager import SessionManager
from .common import fail, ok, tool_errors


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
        run_tcl `save_project_as` or manage_checkpoints(action='write').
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
    async def manage_checkpoints(
        action: str,
        path: str | None = None,
        run: str | None = None,
        scope: str = "incremental",
        dry_run: bool = False,
        session_id: str | None = None,
    ) -> str:
        """List, clean, write, or open Vivado design checkpoints (.dcp).

        Combines the old write_checkpoint / open_checkpoint tools with
        offline DCP hygiene so you do not need run_tcl for checkpoint work.

        Offline (no session):
          list  — scan a project for .dcp files and IncrementalCheckpoint refs
                  in the .xpr (missing refs are the usual post-copy failure).
          clean — delete DCP files and strip incremental refs from the .xpr.
                  scope: 'incremental' (default, utils_1 imports + xpr attrs),
                  'runs' (.runs / .gen), 'all'. dry_run=true previews deletes.

        Session (needs Vivado):
          write    — write the in-memory design to path (.dcp, overwrites).
                     Pass run='synth_1' to open_run first, then write.
          open     — open a standalone .dcp (not a project; runs unavailable).
          open_run — load synth_1 / impl_1 into memory for reports/netlist.
          close    — close_design.
          current  — current_design name / top / part, or open=false.

        After copy/move, if synth fails on a missing DCP: list, then clean,
        then reset_run + run_synthesis. Prefer this over run_tcl.
        """
        act = (action or "").strip().lower()
        offline = {"list", "clean"}
        session_acts = {"write", "open", "open_run", "close", "current"}
        if act not in offline | session_acts:
            return fail(
                "INVALID_PARAMS",
                f"Unknown action {action!r}. Use list, clean, write, open, "
                "open_run, close, or current.",
            )
        if act in offline:
            if not path:
                return fail("INVALID_PARAMS", f"{act} requires path to a .xpr or project directory")
            from ..analysis.checkpoints import CheckpointError, clean_checkpoints, list_checkpoints
            from ..analysis.project_files import ProjectFilesError
            try:
                if act == "list":
                    data = list_checkpoints(path)
                    missing = data.get("missing_count") or 0
                    hint = None
                    if missing:
                        hint = (
                            f"{missing} IncrementalCheckpoint ref(s) are missing on disk. "
                            "That typically breaks the next synth after copy/move. "
                            "manage_checkpoints(action='clean') strips them."
                        )
                    elif not data.get("file_count"):
                        hint = "No .dcp files found. Synthesize or write a checkpoint first."
                    return ok(data, hint)
                data = clean_checkpoints(path, scope=scope, dry_run=dry_run)
                hint = data.pop("hint", None)
                if dry_run:
                    hint = (hint or "dry_run=true: nothing was deleted.") + (
                        " Re-run with dry_run=false to apply."
                    )
                elif data.get("deleted_count") or data.get("xpr_stripped"):
                    hint = hint or (
                        "Incremental DCP refs cleaned. Next: reset_run + run_synthesis "
                        "if the runs still claim Complete."
                    )
                return ok(data, hint)
            except (CheckpointError, ProjectFilesError) as exc:
                return fail(exc.code, str(exc), hint=exc.hint)

        session = manager.get(session_id)
        if act == "write":
            if not path:
                return fail("INVALID_PARAMS", "write requires path (destination .dcp)")
            if run:
                await session.send_command("open_run", {"run": run})
            data = await session.send_command("write_checkpoint", {"path": path})
            return ok(data, hint="Restore later with manage_checkpoints(action='open', path=...)")
        if act == "open":
            if not path:
                return fail("INVALID_PARAMS", "open requires path to a .dcp file")
            data = await session.send_command("open_checkpoint", {"path": path})
            return ok(data, hint="Report/netlist tools now use this checkpoint. Runs are unavailable.")
        if act == "open_run":
            data = await session.send_command("open_run", {"run": run or "synth_1"})
            return ok(data, hint="Design is in memory. get_timing_summary / get_utilization / constraint tools next.")
        if act == "close":
            data = await session.send_command("close_design", {})
            return ok(data)
        data = await session.send_command("current_design", {})
        if not data.get("open"):
            return ok(data, hint="No design in memory. open_run or open a .dcp first.")
        return ok(data)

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
