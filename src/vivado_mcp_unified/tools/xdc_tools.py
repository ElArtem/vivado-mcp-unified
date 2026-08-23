"""XDC diagnostics tools (stage 4): lint, auto-fix, IO placement verification.

Lint and auto-fix are pure Python (no Vivado round-trip needed for the check
itself); the session is only used to discover the project's XDC files when
paths are not passed explicitly. verify_io_placement additionally runs
report_io inside Vivado to compare constraints vs the actual placement.
"""

from __future__ import annotations

from ..analysis.io_parser import parse_report_io
from ..analysis.io_verifier import verify_io_placement as _verify_io
from ..analysis.xdc_auto_fixer import BOARD_PROFILES, apply_fixes, plan_fixes
from ..analysis.xdc_linter import lint_xdc_files
from ..analysis.xdc_parser import parse_xdc_file
from ..session.manager import SessionManager
from .common import fail, ok, tool_errors

_QUERY_TIMEOUT = 30.0
_REPORT_TIMEOUT = 120.0


async def _resolve_xdc_paths(
    manager: SessionManager,
    xdc_paths: list[str] | None,
    session_id: str | None,
) -> list[str]:
    """Explicit paths win; otherwise pull constraint_files from the project."""
    if xdc_paths:
        return list(xdc_paths)
    session = manager.get(session_id)
    info = await session.send_command("get_project_info", {},
                                      timeout=_QUERY_TIMEOUT)
    files = info.get("constraint_files") or []
    return [f for f in files if isinstance(f, str)]


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def xdc_lint(
        xdc_paths: list[str] | None = None,
        session_id: str | None = None,
    ) -> str:
        """Static-check XDC constraint files in <1s, before wasting a synthesis run.

        Pure Python, no Vivado needed when xdc_paths is given; otherwise the
        files are taken from the open project's constrs_1. Detects:
        PIN_CONFLICT (one pin, several ports — also cross-file),
        MISSING_IOSTANDARD (NSTD-1/BIVC-1 risk), DUPLICATE_PORT (later
        constraint silently wins), CLOCK_NO_PERIOD, ENCODING_DEGRADED.
        Supports -dict and traditional set_property syntax plus line
        continuations. Fixable issues -> xdc_auto_fix.
        """
        paths = await _resolve_xdc_paths(manager, xdc_paths, session_id)
        if not paths:
            return ok({"files_checked": [], "issue_count": 0, "issues": []},
                      hint="The project has no XDC files; add_constraints first.")
        report = lint_xdc_files(list(paths))
        data = report.to_dict()
        hint = None
        if data["error_count"]:
            hint = ("Errors must be fixed by hand (pin conflicts need a human "
                    "decision); MISSING_IOSTANDARD / CLOCK_NO_PERIOD can be "
                    "fixed by xdc_auto_fix.")
        elif data["warning_count"]:
            hint = "xdc_auto_fix(dry_run=true) can draft fixes for the warnings."
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def xdc_auto_fix(
        xdc_paths: list[str] | None = None,
        board: str = "",
        dry_run: bool = True,
        session_id: str | None = None,
    ) -> str:
        """Auto-fix safe XDC issues: MISSING_IOSTANDARD and CLOCK_NO_PERIOD.

        dry_run=true (default) only previews the patches; call again with
        dry_run=false to write them (a .bak of each modified file keeps the
        previous version). Never touches pin conflicts or duplicate ports —
        those need a human. board (basys3 / nexys-a7 / arty-a7 / zybo / kc705)
        selects default IOSTANDARD and clock period; empty board falls back to
        LVCMOS33 and skips clock fixes.
        """
        if board and board.lower() not in BOARD_PROFILES:
            known = ", ".join(sorted(BOARD_PROFILES))
            return fail("INVALID_PARAMS", f"Unknown board '{board}'.",
                        hint=f"Supported boards: {known}; or leave board empty.")
        paths = await _resolve_xdc_paths(manager, xdc_paths, session_id)
        if not paths:
            return ok({"patch_count": 0, "patches": []},
                      hint="The project has no XDC files; nothing to fix.")
        plan = plan_fixes(list(paths), board=board)
        if not dry_run and plan.patches:
            plan = apply_fixes(plan)
        data = plan.to_dict()
        hint = None
        if dry_run and plan.patches:
            hint = "Preview only. Re-run with dry_run=false to write the patches."
        elif not dry_run and data["files_modified"]:
            hint = ("Files modified (.bak backups written). Re-run xdc_lint to "
                    "confirm, then reset_run + run_synthesis.")
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def verify_io_placement(session_id: str | None = None) -> str:
        """Compare XDC PACKAGE_PIN constraints against the actual post-route IO placement.

        Reads the project's XDC files (both -dict and traditional syntax) and
        diffs them against report_io from the open design. GT pin mismatches
        are CRITICAL (lane swaps brick links), GPIO mismatches are WARNING.
        Needs a synthesized/implemented design open in the session; run after
        implementation, before generate_bitstream.
        """
        session = manager.get(session_id)
        paths = await _resolve_xdc_paths(manager, None, session_id)
        if not paths:
            return fail("NO_XDC", "The project has no XDC constraint files.")

        constraints = []
        read_errors: list[str] = []
        for p in paths:
            try:
                constraints.extend(parse_xdc_file(p))
            except (FileNotFoundError, OSError) as e:
                read_errors.append(f"{p}: {e}")
        if not constraints:
            return fail(
                "NO_PIN_CONSTRAINTS",
                "No PACKAGE_PIN constraints found in the project's XDC files "
                f"({len(paths)} scanned).",
                hint="; ".join(read_errors) if read_errors else None)

        raw = await session.send_command(
            "run_tcl", {"expr": "report_io -return_string"},
            timeout=_REPORT_TIMEOUT)
        io_report = parse_report_io(str(raw.get("result", "")))
        if not io_report.ports:
            return fail(
                "NO_IO_DATA",
                "report_io returned no port table.",
                hint="Open an implemented design first: get_timing_summary or "
                     "manage_checkpoints(action='open_run', run='impl_1'), then retry.")

        verification = _verify_io(constraints, io_report)
        data = verification.to_dict()
        data["xdc_files"] = paths
        if read_errors:
            data["read_errors"] = read_errors
        hint = None
        crit = [m for m in verification.mismatches if m.severity == "CRITICAL"]
        if crit:
            hint = ("CRITICAL GT pin mismatches - fix the XDC (or drop GT "
                    "PACKAGE_PIN constraints and let the IP place them) before "
                    "generating a bitstream.")
        elif verification.mismatched:
            hint = "Pin mismatches found - review before generate_bitstream."
        return ok(data, hint)
