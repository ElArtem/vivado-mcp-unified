"""Diagnostics tools (stage 4): warning classification, readiness gates,
timing failure analysis, next-step suggestions, IP inspection.

Design note: this MCP server runs on the same host as Vivado, so log files
(runme.log, xsim logs) are read directly from disk — no TCL round-trip is
needed for log contents. The session is used only for state queries
(get_project_info / get_run_status / get_timing_summary) and for reports that
must run inside Vivado (report_timing, report_io, report_ip_status).
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from pathlib import Path

from ..analysis.ip_param_parser import parse_ip_params
from ..analysis.ip_status_parser import parse_ip_status
from ..analysis.suggestion_engine import ProjectState, suggest_next
from ..analysis.violating_path_detector import (
    analyze_path_pattern,
    parse_violating_paths,
)
from ..analysis.warning_parser import (
    WarningReport,
    group_warnings,
    scan_nonstandard_errors,
    scan_runme_text,
)
from ..analysis.warning_snapshot import diff_warnings, load_snapshot, snapshot_cw
from ..session.manager import SessionManager
from .common import fail, ok, tool_errors

logger = logging.getLogger(__name__)

_QUERY_TIMEOUT = 30.0
_REPORT_TIMEOUT = 180.0
_MAX_LOG_SIZE = 50 * 1024 * 1024
_GROUP_LIMIT = 15          # max warning groups per severity in the response
_SIM_LOG_TAIL = 60         # lines tailed from each xsim log


async def _project_info(session) -> dict:
    return await session.send_command("get_project_info", {},
                                      timeout=_QUERY_TIMEOUT)


def _runme_log_path(info: dict, run_name: str) -> Path:
    return (Path(str(info.get("directory", "")))
            / f"{info.get('name', '')}.runs" / run_name / "runme.log")


def _read_text(path: Path) -> str:
    if path.stat().st_size > _MAX_LOG_SIZE:
        raise ValueError(f"log exceeds {_MAX_LOG_SIZE} bytes: {path}")
    return path.read_text(encoding="utf-8", errors="replace")


def _groups_to_dicts(groups, limit: int = _GROUP_LIMIT) -> list[dict]:
    out = [asdict(g) for g in groups[:limit]]
    for g in out:
        g["affected_ports"] = g["affected_ports"][:10]
        if len(g["message_template"]) > 400:
            g["message_template"] = g["message_template"][:400] + "..."
    return out


def _run_status_from_info(info: dict, run_name: str) -> str:
    for r in info.get("runs", []):
        if r.get("name") == run_name:
            return str(r.get("status", ""))
    return ""


def _diagnose_sim_logs(info: dict, fileset: str, tail_n: int) -> dict:
    """Tail <proj>.sim/<fileset>/*/xsim/*.log and scan for non-standard errors."""
    sim_dir = (Path(str(info.get("directory", "")))
               / f"{info.get('name', '')}.sim" / fileset)
    logs = sorted(sim_dir.glob("*/xsim/*.log"))
    entries = []
    for log in logs:
        try:
            lines = _read_text(log).splitlines()
        except (OSError, ValueError) as e:
            entries.append({"log": str(log), "error": str(e)})
            continue
        start = max(0, len(lines) - tail_n)
        body = "\n".join(lines[start:])
        hits = scan_nonstandard_errors(body, start_line=start)
        entries.append({
            "log": str(log),
            "tail": body[-2000:],
            "nonstandard_errors": [asdict(h) for h in hits],
        })
    return {"sim_dir": str(sim_dir), "log_count": len(logs), "logs": entries}


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def get_critical_warnings(
        run_name: str = "impl_1",
        compare_with_last: bool = False,
        tail_n: int = 50,
        session_id: str | None = None,
    ) -> str:
        """Extract and classify ERROR / CRITICAL WARNING from a run's log — the failure-diagnosis entry point.

        Reads <run>/runme.log, groups messages by ID (e.g. 'DRC NSTD-1') with
        a category tag and a concrete fix suggestion for ~18 known IDs. For
        sim_* filesets it tails the xsim logs instead (the real errors never
        reach runme.log). If the run STATUS says ERROR but the log has no
        ERROR: lines, the log tail is scanned for non-standard failures
        (segfault/FATAL/abort...). Every call snapshots the CW list;
        compare_with_last=true adds a resolved/new/persistent diff against the
        previous snapshot - use it to verify a fix actually helped.
        """
        if not 1 <= tail_n <= 500:
            return fail("INVALID_PARAMS", f"tail_n must be 1..500 (got {tail_n})")
        session = manager.get(session_id)
        info = await _project_info(session)

        if run_name.startswith("sim_"):
            data = _diagnose_sim_logs(info, run_name, tail_n)
            hint = None
            if data["log_count"] == 0:
                hint = ("No xsim logs found - launch_simulation may have "
                        "failed before compilation; check its error message.")
            return ok(data, hint)

        log_path = _runme_log_path(info, run_name)
        if not log_path.is_file():
            return fail(
                "LOG_NOT_FOUND", f"runme.log not found: {log_path}",
                hint="The run has not been launched yet, or the run name is "
                     "wrong (see get_project_info runs).")
        text = _read_text(log_path)
        err_list, cw_list, warn_count = scan_runme_text(text)
        error_groups = group_warnings(err_list)
        cw_groups = group_warnings(cw_list)

        report = WarningReport(
            errors=len(err_list), critical_warnings=len(cw_list),
            warnings=warn_count, groups=cw_groups, error_groups=error_groups)

        project_dir = str(info.get("directory") or "") or None
        prev_report, prev_cws = (None, [])
        if compare_with_last:
            prev_report, prev_cws = load_snapshot(run_name, project_dir)
        try:
            snapshot_cw(report, cw_list, run_name, project_dir)
        except (OSError, PermissionError, ValueError) as e:
            logger.warning("CW snapshot failed (run=%s): %s", run_name, e)

        data: dict = {
            "run": run_name,
            "log_path": str(log_path),
            "counts": {"errors": len(err_list),
                       "critical_warnings": len(cw_list),
                       "warnings": warn_count},
            "error_groups": _groups_to_dicts(error_groups),
            "critical_warning_groups": _groups_to_dicts(cw_groups),
        }

        # Run crashed but messageDb is clean -> scan the log tail for
        # non-standard errors (segfault / FATAL / abort / OOM ...).
        status = _run_status_from_info(info, run_name)
        if not err_list and not cw_list and (
                "ERROR" in status.upper() or "ABORT" in status.upper()):
            lines = text.splitlines()
            start = max(0, len(lines) - tail_n)
            hits = scan_nonstandard_errors("\n".join(lines[start:]),
                                           start_line=start)
            data["run_status"] = status
            data["nonstandard_errors"] = [asdict(h) for h in hits]

        if compare_with_last:
            if prev_report is None:
                data["diff"] = None
                data["diff_note"] = ("No previous snapshot - this run is now "
                                     "the baseline for the next comparison.")
            else:
                diff = diff_warnings(prev_cws, cw_list)
                data["diff"] = {
                    "resolved": len(diff.resolved),
                    "new": len(diff.newly_added),
                    "persistent": len(diff.persistent),
                    "new_messages": [c.message[:200]
                                     for c in diff.newly_added[:10]],
                }

        hint = None
        if err_list:
            hint = ("Fix the ERROR groups first (suggestions inline), then "
                    "reset_run + relaunch. Full log: "
                    "read_report_section(path=log_path).")
        elif cw_list:
            hint = ("Review the critical warning groups; xdc_lint/xdc_auto_fix "
                    "cover the IOSTANDARD/pin classes.")
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def check_bitstream_readiness(
        impl_run: str = "impl_1",
        session_id: str | None = None,
    ) -> str:
        """Pre-flight gate before generate_bitstream / programming: READY, WARN or BLOCK.

        One call checks: routing reached route_design Complete, timing is met
        (fast cached WNS/WHS from the run), and how many CRITICAL WARNINGs the
        impl log carries (>=5 blocks, 1-4 warns). BLOCK = do not generate;
        WARN = possible but risky; READY = safe. Run it whenever the user asks
        to 'flash the board' after changes.
        """
        session = manager.get(session_id)
        info = await _project_info(session)
        status = _run_status_from_info(info, impl_run)

        blockers: list[str] = []
        warnings_list: list[str] = []
        degraded: list[str] = []

        is_routed = ("route_design Complete" in status
                     or "write_bitstream" in status)
        if "ERROR" in status.upper():
            blockers.append(f"{impl_run} failed: {status}")
        elif not is_routed:
            blockers.append(
                f"{impl_run} has not completed routing "
                f"(status: {status or 'Not started'})")

        # Timing: fast path via cached run STATS (no open_run).
        wns = whs = None
        try:
            t = await session.send_command(
                "get_timing_summary", {"run": impl_run}, timeout=_REPORT_TIMEOUT)
            wns = t.get("wns")
            whs = t.get("whs")
        except Exception as e:  # noqa: BLE001 - readiness must not crash here
            degraded.append(f"timing query failed: {e}")
        if isinstance(wns, (int, float)) and wns < 0:
            blockers.append(f"setup timing violated (WNS={wns})")
        if isinstance(whs, (int, float)) and whs < 0:
            blockers.append(f"hold timing violated (WHS={whs})")
        if wns is None and is_routed:
            warnings_list.append("timing summary unavailable for the run")

        # Critical warnings from runme.log (direct read).
        cw_count = None
        log_path = _runme_log_path(info, impl_run)
        if log_path.is_file():
            try:
                _, cw_list, _ = scan_runme_text(_read_text(log_path))
                cw_count = len(cw_list)
            except (OSError, ValueError) as e:
                degraded.append(f"runme.log unreadable: {e}")
        else:
            degraded.append("runme.log not found")
        if cw_count is not None and cw_count > 0:
            if cw_count >= 5:
                blockers.append(f"{cw_count} CRITICAL WARNINGs in {impl_run}")
            else:
                warnings_list.append(f"{cw_count} CRITICAL WARNINGs in {impl_run}")

        if blockers:
            verdict = "BLOCK"
        elif warnings_list or degraded:
            verdict = "WARN"
        else:
            verdict = "READY"

        data = {
            "verdict": verdict,
            "impl_run": impl_run,
            "run_status": status,
            "wns": wns, "whs": whs,
            "critical_warnings": cw_count,
            "blockers": blockers,
            "warnings": warnings_list,
            "degraded_checks": degraded,
        }
        hint = None
        if verdict == "BLOCK":
            hint = (f"Do not generate a bitstream yet: "
                    f"get_critical_warnings(run_name='{impl_run}') and "
                    f"analyze_timing_failure() to fix the blockers.")
        elif verdict == "WARN":
            hint = "Review the warnings; generation is possible but risky."
        else:
            hint = "All checks green - generate_bitstream is safe."
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def analyze_timing_failure(
        max_paths: int = 5,
        session_id: str | None = None,
    ) -> str:
        """Explain WHY timing fails: per-path failure pattern + concrete fix.

        Runs report_timing (setup + hold) on the open design, parses each
        violating path (clocks, logic/route delay split, logic levels) and
        classifies it: CDC (add synchronizer / false_path), IO_UNREGISTERED
        (IOB register), HIGH_FANOUT (MAX_FANOUT), LONG_COMBO (pipeline) or
        UNKNOWN. Use after get_timing_summary shows negative WNS/WHS - this is
        the 'what do I do about it' tool. Needs an open design (it opens one
        via the timing handlers if necessary).
        """
        if not 1 <= max_paths <= 20:
            return fail("INVALID_PARAMS", f"max_paths must be 1..20 (got {max_paths})")
        session = manager.get(session_id)

        # Ensure a design is open: get_timing_paths opens synth/impl design.
        await session.send_command(
            "get_timing_paths", {"max_paths": 1}, timeout=_REPORT_TIMEOUT)

        marked = ""
        for kind, delay in (("setup", "max"), ("hold", "min")):
            raw = await session.send_command(
                "run_tcl",
                {"expr": f"report_timing -delay_type {delay} "
                         f"-max_paths {max_paths} -nworst 1 -return_string"},
                timeout=_REPORT_TIMEOUT)
            marked += (f"VMCP_PATH_START:type={kind}\n"
                       f"{raw.get('result', '')}\n"
                       f"VMCP_PATH_END:type={kind}\n")

        paths = parse_violating_paths(marked)
        results = []
        for p in paths:
            tag, advice = analyze_path_pattern(p)
            entry = asdict(p)
            entry["pattern"] = tag
            entry["advice"] = advice
            results.append(entry)

        data = {"violating_path_count": len(paths), "paths": results}
        if not paths:
            return ok(data,
                      hint="No violating paths - timing is met (or no timing "
                           "constraints exist; check get_timing_summary).")
        patterns = {r["pattern"] for r in results}
        return ok(data,
                  hint=f"Patterns found: {', '.join(sorted(patterns))}. Apply "
                       "the per-path advice, then reset_run + rerun the flow.")

    @mcp.tool()
    @tool_errors
    async def get_next_suggestion(session_id: str | None = None) -> str:
        """Suggest the next step for the current project (decision table over project state).

        Looks at sources/top/XDC/testbench presence and synth/impl run states,
        and returns the matched stage, the reasons and concrete tool calls to
        run next (e.g. 'testbench never simulated -> launch_simulation first',
        'routing done -> check_bitstream_readiness'). Good first call when
        taking over an unfamiliar session or when unsure what to do next.
        """
        session = manager.get(session_id)
        try:
            info = await _project_info(session)
        except Exception as e:  # NO_PROJECT and friends -> rule 1
            state = ProjectState(error=str(e))
            info = {}
        else:
            state = ProjectState(
                project_name=str(info.get("name", "")),
                project_dir=str(info.get("directory", "")),
                part=str(info.get("part", "")),
                top=str(info.get("top", "")),
                synth_status=_run_status_from_info(info, "synth_1"),
                impl_status=_run_status_from_info(info, "impl_1"),
                source_count=int(info.get("source_count", 0) or 0),
                constraint_count=int(info.get("constraint_count", 0) or 0),
                sim_count=int(info.get("sim_only_count", 0) or 0),
            )
        suggestion = suggest_next(state)
        return ok({
            "stage": suggestion.stage,
            "summary": suggestion.summary,
            "reasons": suggestion.reasons,
            "actions": suggestion.actions,
            "project": {k: info.get(k) for k in
                        ("name", "part", "top") if info.get(k)},
        })

    @mcp.tool()
    @tool_errors
    async def get_pre_commit_summary(
        impl_run: str = "impl_1",
        session_id: str | None = None,
    ) -> str:
        """One-shot project metrics snapshot formatted for a git commit body.

        Samples project/part/top, timing (WNS/WHS), utilization (LUT/FF/BRAM/
        DSP percentages) and ERROR/CW counts of the impl run, and returns both
        the structured numbers and a ready-to-paste markdown block. Any failed
        sample degrades the verdict tag (READY/WARN/FAIL/DEGRADED) instead of
        being silently omitted - the summary never lies.
        """
        session = manager.get(session_id)
        failures: list[str] = []

        info: dict = {}
        try:
            info = await _project_info(session)
        except Exception as e:  # noqa: BLE001
            failures.append(f"project info: {e}")

        wns = whs = None
        try:
            t = await session.send_command(
                "get_timing_summary", {"run": impl_run}, timeout=_REPORT_TIMEOUT)
            wns, whs = t.get("wns"), t.get("whs")
        except Exception as e:  # noqa: BLE001
            failures.append(f"timing: {e}")

        # Plugin returns {"summary": [{name, used[, available, percent]}]};
        # the fast cached path has counts only (no percent).
        util: dict = {}
        util_counts: dict = {}
        try:
            u = await session.send_command(
                "get_utilization", {"run": impl_run}, timeout=_REPORT_TIMEOUT)
            for row in u.get("summary", []):
                name = str(row.get("name", ""))
                if "percent" in row:
                    util[name] = row.get("percent")
                elif "used" in row:
                    util_counts[name] = row.get("used")
        except Exception as e:  # noqa: BLE001
            failures.append(f"utilization: {e}")

        err_count = cw_count = None
        log_path = _runme_log_path(info, impl_run) if info else None
        if log_path and log_path.is_file():
            try:
                errs, cws, _ = scan_runme_text(_read_text(log_path))
                err_count, cw_count = len(errs), len(cws)
            except (OSError, ValueError) as e:
                failures.append(f"runme.log: {e}")
        else:
            failures.append("runme.log not found")

        verdict = "READY"
        if err_count:
            verdict = "FAIL"
        elif (isinstance(wns, (int, float)) and wns < 0) or \
             (isinstance(whs, (int, float)) and whs < 0):
            verdict = "FAIL"
        elif (cw_count or 0) > 0 or any(
                isinstance(v, (int, float)) and v >= 90 for v in util.values()):
            verdict = "WARN"
        if failures and verdict == "READY":
            verdict = "DEGRADED"

        md = [f"### Vivado build summary [{verdict}]"]
        if info:
            md.append(f"- project: {info.get('name')} ({info.get('part')}), "
                      f"top {info.get('top')}")
        if wns is not None or whs is not None:
            md.append(f"- timing: WNS={wns} ns, WHS={whs} ns")
        if util:
            md.append("- utilization: " + ", ".join(
                f"{k} {v}%" for k, v in util.items()))
        elif util_counts:
            md.append("- utilization (counts, no %): " + ", ".join(
                f"{k}={v}" for k, v in util_counts.items()))
        if err_count is not None:
            md.append(f"- {impl_run}: {err_count} errors, "
                      f"{cw_count} critical warnings")
        if failures:
            md.append("- degraded samples: " + "; ".join(failures))

        return ok({
            "verdict": verdict,
            "project": {k: info.get(k) for k in ("name", "part", "top")},
            "wns": wns, "whs": whs,
            "utilization_percent": util,
            "utilization_used": util_counts,
            "errors": err_count, "critical_warnings": cw_count,
            "sample_failures": failures,
            "markdown": "\n".join(md),
        })

    @mcp.tool()
    @tool_errors
    async def inspect_ip_params(
        ip_name: str,
        filter: str = "",
        session_id: str | None = None,
    ) -> str:
        """List all CONFIG.* parameters of an IP instance (including GUI-hidden ones).

        Queries the live project for the IP's full parameter set - the way to
        check GT lane mappings, hidden enables etc. filter matches
        case-insensitively against parameter name or value (e.g. 'gt', 'loc',
        'lane'). For offline comparison of two .xci files use compare_xci.
        """
        session = manager.get(session_id)
        # get_ips objects expose the VLNV string as IPDEF (VLNV is only a
        # property of get_ipdefs); catch keeps it working across versions.
        expr = (
            f"set __ip [get_ips -quiet {{{ip_name}}}]; "
            "if {$__ip eq \"\"} { set __out \"VMCP_IP_PARAM_ERROR:not found\" "
            "} else { "
            "set __vlnv \"\"; "
            "if {[catch {set __vlnv [get_property IPDEF $__ip]}]} { "
            "catch {set __vlnv [get_property VLNV $__ip]} }; "
            "set __out \"VMCP_IP_INFO:$__vlnv\\n\"; "
            "foreach __p [list_property $__ip] { "
            "if {[string match CONFIG.* $__p]} { "
            "append __out \"VMCP_IP_PARAM:$__p|[get_property $__p $__ip]\\n\" } }; "
            "append __out \"VMCP_IP_PARAM_DONE\" }; set __out"
        )
        raw = await session.send_command("run_tcl", {"expr": expr},
                                         timeout=_REPORT_TIMEOUT)
        report = parse_ip_params(str(raw.get("result", "")), ip_name)
        if report is None:
            return fail("IP_NOT_FOUND", f"IP '{ip_name}' not found in the project.",
                        hint="run_tcl('get_ips') lists available IP instances.")
        params = report.filter(filter)
        shown = [{"name": p.short_name, "value": p.value} for p in params[:100]]
        data = {
            "ip_name": report.ip_name, "vlnv": report.vlnv,
            "total_params": report.total_count,
            "matched": len(params), "params": shown,
        }
        hint = None
        if len(params) > 100:
            hint = f"{len(params) - 100} more matched - narrow the filter."
        return ok(data, hint)

    @mcp.tool()
    @tool_errors
    async def get_ip_status(session_id: str | None = None) -> str:
        """Check version status of all IPs in the project: up-to-date, needs upgrade, locked.

        Wraps report_ip_status. Old projects often carry IPs pinned to an
        older Vivado version - locked IPs must be upgraded (or explicitly
        unlocked) before synthesis will use them. Call after open_project on a
        project created with a different Vivado version.
        """
        session = manager.get(session_id)
        raw = await session.send_command(
            "run_tcl", {"expr": "report_ip_status -return_string"},
            timeout=_REPORT_TIMEOUT)
        report = parse_ip_status(str(raw.get("result", "")))
        data = report.to_dict()
        hint = None
        if data["upgrade_required"]:
            hint = ("Upgrade with run_tcl('upgrade_ip [get_ips]') then "
                    "regenerate output products; locked IPs list which "
                    "specifically need it.")
        elif data["total"] == 0:
            hint = "No IP instances in the project (or no project open)."
        return ok(data, hint)
