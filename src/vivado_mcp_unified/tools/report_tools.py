"""Report tools: timing, utilization, DRC, power, messages.

Context-budget strategy: structured/small answers come inline; potentially
huge text reports are written to a file by Vivado and read back page by page
with read_report_section (regex search + line ranges), so no tool response
blows up the LLM context.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from .. import config
from ..session.manager import SessionManager
from .common import clip_text, fail, ok, tool_errors

_INLINE_LIMIT = 10_000  # chars for inline report text
_MAX_SECTION_LINES = 500
_MAX_SEARCH_MATCHES = 50


def _report_path(session_id: str, kind: str) -> str:
    directory = config.reports_dir(session_id)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return str(directory / f"{kind}-{stamp}.rpt")


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def get_timing_summary(
        run: str = "impl_1",
        session_id: str | None = None,
    ) -> str:
        """Get WNS/TNS/WHS/THS for a run — the first thing to check after impl.

        Fast (<1 s) when the run has cached stats; otherwise Vivado opens the
        design and generates the report (can take minutes on large designs).
        WNS >= 0 means setup timing is met. If WNS < 0, continue with
        get_timing_paths to see the failing paths.
        """
        session = manager.get(session_id)
        data = await session.send_command("get_timing_summary", {"run": run})
        report = data.get("report")
        if isinstance(report, str):
            data["report"], _ = clip_text(report, _INLINE_LIMIT)
        wns = data.get("wns")
        hint = None
        if isinstance(wns, (int, float)):
            hint = ("Setup timing met." if wns >= 0 else
                    f"Setup timing FAILED (WNS={wns} ns). Next: get_timing_paths.")
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def get_timing_paths(
        max_paths: int = 10,
        delay_type: str = "max",
        session_id: str | None = None,
    ) -> str:
        """List the worst timing paths: slack, startpoint, endpoint, clock group.

        delay_type: 'max' = setup (default), 'min' = hold, 'min_max' = both.
        Opens the implemented design if not already open (first call may take
        a while). Use after get_timing_summary shows negative slack.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "get_timing_paths", {"max_paths": max_paths, "delay_type": delay_type})
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def get_utilization(run: str = "impl_1", session_id: str | None = None) -> str:
        """Get resource utilization (LUTs, registers, BRAM, DSP, IO).

        Fast path returns cached run stats (counts only); the slow path parses
        the full report with percentages. Values come as a 'summary' list.
        """
        session = manager.get(session_id)
        data = await session.send_command("get_utilization", {"run": run})
        report = data.get("report")
        if isinstance(report, str):
            data["report"], _ = clip_text(report, _INLINE_LIMIT)
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def get_messages(
        severity: str = "ERROR",
        limit: int = 50,
        session_id: str | None = None,
    ) -> str:
        """Get Vivado messages filtered by severity.

        severity: 'ERROR', 'CRITICAL WARNING', 'WARNING', 'INFO'. The first
        stop when anything fails (run, open_project, report). Messages carry
        IDs like [Synth 8-439] that identify the exact problem class.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "get_messages", {"severity": severity, "limit": limit})
        return ok(data)

    def _big_report_tool(command: str, kind: str):
        async def impl(session_id: str | None, extra: dict | None = None) -> str:
            session = manager.get(session_id)
            path = _report_path(session.session_id, kind)
            params = dict(extra or {})
            params["path"] = path
            data = await session.send_command(command, params)
            return ok(data, hint="Full report saved to 'path'. Read it selectively with "
                                 "read_report_section(path, search=..., start_line=...).")
        return impl

    _drc = _big_report_tool("get_drc", "drc")
    _power = _big_report_tool("get_power_report", "power")
    _cdc = _big_report_tool("get_cdc_report", "cdc")
    _methodology = _big_report_tool("get_methodology_violations", "methodology")
    _io = _big_report_tool("get_io_report", "io")
    _fanout = _big_report_tool("get_fanout_report", "fanout")

    @mcp.tool()
    @tool_errors
    async def get_drc(session_id: str | None = None) -> str:
        """Run design rule checks (report_drc) on the open/implemented design.

        The full report is written to a file (path in the response, first 2000
        chars inline as 'head'); read details with read_report_section. Check
        before generate_bitstream if implementation reported warnings.
        """
        return await _drc(session_id)

    @mcp.tool()
    @tool_errors
    async def get_power_report(session_id: str | None = None) -> str:
        """Estimate power consumption (report_power) of the implemented design.

        Full report goes to a file; response has path + head. Note: vectorless
        estimates are rough; treat as relative guidance.
        """
        return await _power(session_id)

    @mcp.tool()
    @tool_errors
    async def get_cdc_report(session_id: str | None = None) -> str:
        """Analyze clock-domain crossings (report_cdc).

        Full report goes to a file; search it for 'Critical' with
        read_report_section. Essential when the design has multiple clocks and
        shows intermittent failures.
        """
        return await _cdc(session_id)

    @mcp.tool()
    @tool_errors
    async def get_methodology_violations(session_id: str | None = None) -> str:
        """Run methodology checks (report_methodology): TIMING-*, XDC*, SYNTH-* rules.

        Full report goes to a file. Useful when timing is unstable between
        runs or constraints look suspicious.
        """
        return await _methodology(session_id)

    @mcp.tool()
    @tool_errors
    async def get_io_report(session_id: str | None = None) -> str:
        """Report IO placement: pins, standards, banks (report_io). File + head."""
        return await _io(session_id)

    @mcp.tool()
    @tool_errors
    async def get_fanout_report(max_nets: int = 20, session_id: str | None = None) -> str:
        """Report the highest-fanout nets (report_high_fanout_nets). File + head.

        High-fanout control signals are a common cause of failed timing; check
        this when get_timing_paths shows large net delays.
        """
        return await _fanout(session_id, {"max_nets": max_nets})

    @mcp.tool()
    @tool_errors
    async def read_report_section(
        path: str,
        start_line: int = 1,
        max_lines: int = 100,
        search: str | None = None,
    ) -> str:
        """Read part of a report file previously saved by a report tool.

        Two modes:
          - search given: return lines matching the regex (case-insensitive),
            with line numbers — then fetch context via start_line around a hit.
          - no search: return max_lines lines starting at start_line (1-based).
        Works on any text file (also Vivado runme.log etc.), no session needed.
        """
        file = Path(path)
        if not file.is_file():
            return fail("FILE_NOT_FOUND", f"No such report file: {path}")
        max_lines = min(max_lines, _MAX_SECTION_LINES)
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)

        if search is not None:
            try:
                rx = re.compile(search, re.IGNORECASE)
            except re.error as exc:
                return fail("BAD_REGEX", f"Invalid regex: {exc}")
            matches = [{"line": i + 1, "text": text}
                       for i, text in enumerate(lines) if rx.search(text)]
            clipped = matches[:_MAX_SEARCH_MATCHES]
            hint = None
            if len(matches) > len(clipped):
                hint = (f"{len(matches)} matches total, showing first {len(clipped)}. "
                        "Narrow the regex or read around a line with start_line.")
            return ok({"path": path, "total_lines": total,
                       "match_count": len(matches), "matches": clipped}, hint)

        start = max(start_line, 1)
        chunk = lines[start - 1:start - 1 + max_lines]
        next_line = start + len(chunk)
        hint = None
        if next_line <= total:
            hint = f"More content: continue with start_line={next_line} (total {total} lines)."
        return ok({"path": path, "total_lines": total, "start_line": start,
                   "lines": chunk}, hint)
