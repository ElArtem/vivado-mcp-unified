"""Offline tools (stage 4): parse Vivado artifacts without a Vivado session.

All tools here work on plain files (.xpr / .bit / .ltx / .xci / report text /
HDL sources) and never touch the plugin transport, so they respond instantly
and work even when no Vivado is running.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path

from ..analysis.bit_header_parser import parse_bit
from ..analysis.io_parser import parse_report_io
from ..analysis.ltx_parser import parse_ltx as _parse_ltx
from ..analysis.timing_parser import parse_timing_summary
from ..analysis.util_parser import parse_utilization
from ..analysis.verilog_compile_check import compile_check
from ..analysis.xci_parser import compare_xci_configs, parse_xci
from ..analysis.xpr_parser import parse_xpr as _parse_xpr
from .common import fail, ok, tool_errors

_MAX_REPORT_SIZE = 20 * 1024 * 1024
_LIST_LIMIT = 40  # max entries per file list in parse_xpr output


def _clip_list(items: list, limit: int = _LIST_LIMIT) -> tuple[list, int]:
    """Return (clipped_items, omitted_count)."""
    if len(items) <= limit:
        return items, 0
    return items[:limit], len(items) - limit


def register(mcp, manager) -> None:  # manager unused; uniform signature

    @mcp.tool()
    @tool_errors
    async def parse_xpr(path: str) -> str:
        """Parse a Vivado .xpr project file offline (no Vivado needed).

        Instant project summary without open_project: part, top module,
        source/constraint/sim files, IP instances (.xci/.bd), runs with
        strategies, and $PPRDIR-style path macros. Use it to inspect an
        unfamiliar project before deciding to start a session; for a live
        project prefer get_project_info.
        """
        cfg = _parse_xpr(path)
        design, design_omitted = _clip_list([f.path_resolved for f in cfg.design_srcs])
        constrs, constrs_omitted = _clip_list([f.path_resolved for f in cfg.constrs])
        sims, sims_omitted = _clip_list([f.path_resolved for f in cfg.sim_srcs])
        ips, ips_omitted = _clip_list([f.path_resolved for f in cfg.ips])
        data = {
            "file_path": cfg.file_path,
            "project_dir": cfg.project_dir,
            "vivado_version": f"{cfg.version}.{cfg.minor}",
            "part": cfg.part,
            "top": cfg.top,
            "sim_top": cfg.sim_top,
            "design_srcs": design,
            "constrs": constrs,
            "sim_srcs": sims,
            "ips": ips,
            "omitted": {"design_srcs": design_omitted, "constrs": constrs_omitted,
                        "sim_srcs": sims_omitted, "ips": ips_omitted},
            "runs": [asdict(r) for r in cfg.runs],
        }
        hint = None
        if any(v for v in data["omitted"].values()):
            hint = "Long file lists were clipped; parse the .xpr again offline or open the project for full listings."
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def parse_bit_header(path: str) -> str:
        """Read a .bit bitstream header offline: design name, target part, build date/time, SHA256.

        Use before programming a board to confirm the bitstream matches the
        device (part_normalized lacks the speed grade — compare prefixes), or
        to identify an unknown .bit. Reads only the header; SHA256 is streamed
        over the whole file for delivery reconciliation.
        """
        header = parse_bit(path)
        return ok(header.to_dict(),
                  hint="part_normalized has no speed grade (the .bit header "
                       "omits it) - compare it as a prefix of the project part.")

    @mcp.tool()
    @tool_errors
    async def parse_ltx(path: str) -> str:
        """Parse a .ltx debug-probes file offline: ILA cores and their probes.

        Lists each ILA core with probe names, widths and mapped nets — check
        trigger setups before connecting to hardware. Supports the JSON .ltx
        of Vivado 2019.1+; legacy XML .ltx is rejected with a clear error.
        """
        cfg = _parse_ltx(path)
        data = cfg.to_dict()
        total_probes = sum(len(c["probes"]) for c in data["cores"])
        data["ila_count"] = sum(1 for c in data["cores"] if c["is_ila"])
        data["probe_count"] = total_probes
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def parse_report_file(path: str, kind: str = "auto") -> str:
        """Parse a saved Vivado report file offline into structured data.

        Supports report_timing_summary (WNS/TNS/WHS + worst paths),
        report_utilization (per-resource used/available/percent with 70%/90%
        thresholds) and report_io (port/pin table). kind: 'auto' (default,
        sniffs the content), 'timing', 'utilization', 'io'.

        Typical input: files saved by the report tools under
        ~/.vivado-mcp-unified/reports/ (see their report_path), or any .rpt
        you have on disk. For raw text excerpts use read_report_section
        instead.
        """
        p = Path(path)
        if not p.is_file():
            return fail("NOT_FOUND", f"File does not exist: {path}")
        if p.stat().st_size > _MAX_REPORT_SIZE:
            return fail("TOO_LARGE", f"Report exceeds {_MAX_REPORT_SIZE} bytes",
                        hint="Use read_report_section for selective reading.")
        text = p.read_text(encoding="utf-8", errors="replace")

        detected = kind
        if kind == "auto":
            if "Design Timing Summary" in text:
                detected = "timing"
            elif "Pin Number" in text or "Port Name" in text:
                detected = "io"
            elif "Site Type" in text or "Slice LUTs" in text:
                detected = "utilization"
            else:
                return fail(
                    "UNRECOGNIZED",
                    "Could not detect report type from content.",
                    hint="Pass kind='timing'|'utilization'|'io' explicitly, or "
                         "use read_report_section for raw text.")

        if detected == "timing":
            report = parse_timing_summary(text)
            data = report.to_dict()
        elif detected == "utilization":
            u = parse_utilization(text)
            data = u.to_dict()
            if u.parse_error:
                data["parse_error"] = u.parse_error
        elif detected == "io":
            io = parse_report_io(text)
            ports, omitted = _clip_list([asdict(pt) for pt in io.ports], 100)
            data = {"port_count": len(io.ports), "ports": ports,
                    "omitted": omitted}
        else:
            return fail("INVALID_PARAMS",
                        f"Unknown kind '{kind}' (auto/timing/utilization/io)")
        return ok({"kind": detected, "file": str(p), "report": data})

    @mcp.tool()
    @tool_errors
    async def compare_xci(file_a: str, file_b: str, show_all: bool = False) -> str:
        """Diff two .xci IP configuration files offline (no Vivado session).

        Compares CONFIG parameters of two IP instances: modified values and
        params present in only one file. Use for migrating IP configs between
        boards/projects or hunting down why two 'identical' IPs behave
        differently. show_all=true additionally returns identical params.
        """
        cfg_a = parse_xci(file_a)
        cfg_b = parse_xci(file_b)
        result = compare_xci_configs(cfg_a, cfg_b)
        data = result.to_dict()
        if show_all:
            all_params, omitted = _clip_list(
                [{"param": n, "value_a": a, "value_b": b}
                 for n, a, b in result.all_params], 200)
            data["all_params"] = all_params
            data["all_params_omitted"] = omitted
        hint = None
        if not result.ip_match:
            hint = ("The two files are different IP types/versions - the "
                    "param diff may not be meaningful.")
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def verilog_compile_check(
        files: list[str],
        tool: str = "auto",
        timeout_sec: float = 30.0,
    ) -> str:
        """Fast Verilog/SystemVerilog syntax + elaboration check via iverilog/verilator.

        ~50x faster than a Vivado synthesis round-trip: use it right after
        editing RTL, before run_synthesis. Requires iverilog or verilator on
        the machine (dnf/apt install iverilog | verilator); if neither is
        installed, returns a SKIP with install hints instead of failing.
        VHDL is not supported (SKIP with guidance). tool: auto|iverilog|verilator.
        """
        if not files:
            return fail("INVALID_PARAMS", "files must contain at least one path")
        if tool not in ("auto", "iverilog", "verilator"):
            return fail("INVALID_PARAMS",
                        f"Unknown tool '{tool}' (auto/iverilog/verilator)")
        report = await asyncio.to_thread(
            compile_check, list(files), tool=tool, timeout=timeout_sec)
        data = report.to_dict()
        hint = None
        if not report.tool_available:
            hint = report.install_hint or "Install iverilog or verilator."
        elif report.errors:
            hint = "Fix the errors above before run_synthesis."
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def manage_project_files(
        action: str,
        source: str,
        destination: str | None = None,
        new_name: str | None = None,
        include_generated: bool = True,
        overwrite: bool = False,
    ) -> str:
        """Copy, move, or rename a Vivado project on disk (no Vivado, no delete).

        A project is the .xpr plus sibling dirs ({name}.srcs, .runs, .cache, …).
        This copies/moves that whole cluster and rewrites the .xpr Path= plus
        any absolute paths that still pointed at the old directory.

        action: copy | move | rename  (delete is not offered)
        source: .xpr path or the project directory
        destination: new project directory (required for copy/move)
        new_name: new .xpr stem (required for rename; optional on copy/move)
        include_generated: copy .runs/.cache/.gen too (default true so a
          previously-built project stays built). Ignored for move (always full).
        overwrite: replace destination if it already looks like a Vivado project

        After copy/move, open_project on the new .xpr. If synth then fails on a
        missing DCP, call manage_checkpoints(action='list') then 'clean'.
        """
        from ..analysis.project_files import (
            ProjectFilesError,
        )
        from ..analysis.project_files import (
            manage_project_files as _run,
        )
        try:
            data = _run(
                action,
                source,
                destination=destination,
                new_name=new_name,
                include_generated=include_generated,
                overwrite=overwrite,
            )
        except ProjectFilesError as exc:
            return fail(exc.code, str(exc), hint=exc.hint)
        if data["action"] == "copy":
            hint = (
                f"Copied to {data['xpr']}. Next: open_project on that path. "
                "If synth complains about a DCP, manage_checkpoints(action='clean')."
            )
        elif data["action"] == "move":
            hint = f"Moved to {data['xpr']}. Open that .xpr; the old path is gone."
        else:
            hint = f"Renamed to {data['xpr']}. Use this path with open_project."
        return ok(data, hint)
