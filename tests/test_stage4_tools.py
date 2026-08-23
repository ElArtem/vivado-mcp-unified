"""Stage 4 tools: offline parsers, XDC lint, diagnostics wiring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from mcp.server.fastmcp import FastMCP

from vivado_mcp_unified.session.manager import SessionManager
from vivado_mcp_unified.tools import (
    diag_tools,
    offline_tools,
    session_tools,
    xdc_tools,
)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
async def env(fake_vmcp):
    mcp = FastMCP("test")
    manager = SessionManager()
    session_tools.register(mcp, manager)
    offline_tools.register(mcp, manager)
    xdc_tools.register(mcp, manager)
    diag_tools.register(mcp, manager)
    await manager.start_session(mode="attach", port=fake_vmcp.port)
    yield mcp, manager, fake_vmcp
    await manager.shutdown()


async def _call(mcp: FastMCP, name: str, args: dict) -> dict:
    parts = await mcp.call_tool(name, args)
    content = parts[0] if isinstance(parts, tuple) else parts
    return json.loads(content[0].text)


# ---------------------------------------------------------------- offline --

async def test_parse_xpr_fixture(env):
    mcp, _, _ = env
    resp = await _call(mcp, "parse_xpr", {"path": str(FIXTURES / "sample_project.xpr")})
    assert resp["ok"] is True
    assert resp["data"]["part"]
    assert isinstance(resp["data"]["runs"], list)


async def test_parse_bit_header_fixture(env):
    mcp, _, _ = env
    resp = await _call(mcp, "parse_bit_header",
                       {"path": str(FIXTURES / "sample_header.bit")})
    assert resp["ok"] is True
    assert resp["data"]["part_normalized"].startswith("xc")
    assert len(resp["data"]["sha256"]) == 64


async def test_parse_report_file_autodetects_timing(env):
    mcp, _, _ = env
    resp = await _call(mcp, "parse_report_file",
                       {"path": str(FIXTURES / "sample_report_timing.txt")})
    assert resp["ok"] is True
    assert resp["data"]["kind"] == "timing"
    assert "wns" in resp["data"]["report"]["summary"]


async def test_parse_report_file_unrecognized(env, tmp_path):
    mcp, _, _ = env
    p = tmp_path / "junk.rpt"
    p.write_text("nothing vivado-ish here")
    resp = await _call(mcp, "parse_report_file", {"path": str(p)})
    assert resp["ok"] is False
    assert resp["error"]["code"] == "UNRECOGNIZED"


async def test_compare_xci_fixtures(env):
    mcp, _, _ = env
    resp = await _call(mcp, "compare_xci", {
        "file_a": str(FIXTURES / "sample_a.xci"),
        "file_b": str(FIXTURES / "sample_b.xci")})
    assert resp["ok"] is True
    assert "diff_count" in resp["data"]


# -------------------------------------------------------------------- xdc --

async def test_xdc_lint_explicit_paths(env, tmp_path):
    mcp, _, _ = env
    xdc = tmp_path / "bad.xdc"
    xdc.write_text(
        "set_property PACKAGE_PIN W5 [get_ports clk]\n"
        "set_property PACKAGE_PIN W5 [get_ports led]\n"
        "create_clock -name sys [get_ports clk]\n")
    resp = await _call(mcp, "xdc_lint", {"xdc_paths": [str(xdc)]})
    assert resp["ok"] is True
    rules = {i["rule"] for i in resp["data"]["issues"]}
    assert "PIN_CONFLICT" in rules
    assert "CLOCK_NO_PERIOD" in rules


async def test_xdc_lint_paths_from_project(env, tmp_path):
    mcp, _, fake = env
    xdc = tmp_path / "proj.xdc"
    xdc.write_text("set_property PACKAGE_PIN W5 [get_ports clk]\n")
    fake.handlers["get_project_info"] = {
        "name": "p", "directory": str(tmp_path),
        "constraint_files": [str(xdc)], "runs": []}
    resp = await _call(mcp, "xdc_lint", {})
    assert resp["ok"] is True
    assert resp["data"]["files_checked"] == [str(xdc)]
    # missing IOSTANDARD must be flagged
    rules = {i["rule"] for i in resp["data"]["issues"]}
    assert "MISSING_IOSTANDARD" in rules


async def test_xdc_auto_fix_dry_run_previews(env, tmp_path):
    mcp, _, _ = env
    xdc = tmp_path / "fix.xdc"
    original = "set_property PACKAGE_PIN W5 [get_ports clk]\n"
    xdc.write_text(original)
    resp = await _call(mcp, "xdc_auto_fix",
                       {"xdc_paths": [str(xdc)], "board": "basys3"})
    assert resp["ok"] is True
    assert resp["data"]["patch_count"] >= 1
    assert xdc.read_text() == original  # dry run must not write


# ------------------------------------------------------------ diagnostics --

def _project_info(tmp_path, runs=None):
    return {"name": "proj", "directory": str(tmp_path), "part": "xc7a35t",
            "top": "top", "source_count": 1, "constraint_count": 1,
            "sim_only_count": 0, "constraint_files": [],
            "runs": runs or [
                {"name": "synth_1", "status": "synth_design Complete!"},
                {"name": "impl_1", "status": "route_design Complete!"}]}


async def test_get_critical_warnings_reads_runme(env, tmp_path):
    mcp, _, fake = env
    fake.handlers["get_project_info"] = _project_info(tmp_path)
    log_dir = tmp_path / "proj.runs" / "impl_1"
    log_dir.mkdir(parents=True)
    (log_dir / "runme.log").write_text(
        "INFO: ok\n"
        "CRITICAL WARNING: [DRC NSTD-1] port 'led' has no IOSTANDARD [a.xdc:3]\n"
        "ERROR: [Place 30-58] placement failed\n"
        "WARNING: minor thing\n")
    resp = await _call(mcp, "get_critical_warnings", {"run_name": "impl_1"})
    assert resp["ok"] is True
    counts = resp["data"]["counts"]
    assert counts == {"errors": 1, "critical_warnings": 1, "warnings": 1}
    cats = {g["category"] for g in resp["data"]["critical_warning_groups"]}
    assert "UNSPECIFIED_IOSTANDARD" in cats
    err_cats = {g["category"] for g in resp["data"]["error_groups"]}
    assert "PLACE_FAILED" in err_cats


async def test_check_bitstream_readiness_block_on_wns(env, tmp_path):
    mcp, _, fake = env
    fake.handlers["get_project_info"] = _project_info(tmp_path)
    fake.handlers["get_timing_summary"] = {"wns": -1.25, "whs": 0.1}
    log_dir = tmp_path / "proj.runs" / "impl_1"
    log_dir.mkdir(parents=True)
    (log_dir / "runme.log").write_text("all fine\n")
    resp = await _call(mcp, "check_bitstream_readiness", {})
    assert resp["ok"] is True
    assert resp["data"]["verdict"] == "BLOCK"
    assert any("WNS" in b or "setup" in b for b in resp["data"]["blockers"])


async def test_check_bitstream_readiness_ready(env, tmp_path):
    mcp, _, fake = env
    fake.handlers["get_project_info"] = _project_info(tmp_path)
    fake.handlers["get_timing_summary"] = {"wns": 2.5, "whs": 0.1}
    log_dir = tmp_path / "proj.runs" / "impl_1"
    log_dir.mkdir(parents=True)
    (log_dir / "runme.log").write_text("clean run\n")
    resp = await _call(mcp, "check_bitstream_readiness", {})
    assert resp["data"]["verdict"] == "READY"


async def test_analyze_timing_failure_patterns(env):
    mcp, _, fake = env
    fake.handlers["get_timing_paths"] = {"paths": []}
    report_text = (FIXTURES / "sample_violating_paths.txt").read_text()

    def run_tcl(req):
        expr = req.get("params", {}).get("expr", "")
        result = report_text if "delay_type max" in expr else ""
        return {"type": "result", "status": "ok", "data": {"result": result}}

    fake.handlers["run_tcl"] = run_tcl
    resp = await _call(mcp, "analyze_timing_failure", {"max_paths": 5})
    assert resp["ok"] is True
    assert resp["data"]["violating_path_count"] > 0
    for p in resp["data"]["paths"]:
        assert p["pattern"]
        assert p["advice"]


async def test_get_next_suggestion_no_sources(env, tmp_path):
    mcp, _, fake = env
    info = _project_info(tmp_path)
    info["source_count"] = 0
    fake.handlers["get_project_info"] = info
    resp = await _call(mcp, "get_next_suggestion", {})
    assert resp["ok"] is True
    assert resp["data"]["stage"] == "no_source"
    assert any("add_sources" in a for a in resp["data"]["actions"])


async def test_inspect_ip_params_parses_marker_output(env):
    mcp, _, fake = env

    def run_tcl(req):
        text = ("VMCP_IP_INFO:xilinx.com:ip:xdma:4.1\n"
                "VMCP_IP_PARAM:CONFIG.PCIE_LINK_SPEED|5.0_GT/s\n"
                "VMCP_IP_PARAM:CONFIG.GT_LOC|X0Y0\n"
                "VMCP_IP_PARAM_DONE")
        return {"type": "result", "status": "ok", "data": {"result": text}}

    fake.handlers["run_tcl"] = run_tcl
    resp = await _call(mcp, "inspect_ip_params",
                       {"ip_name": "xdma_0", "filter": "gt"})
    assert resp["ok"] is True
    assert resp["data"]["vlnv"] == "xilinx.com:ip:xdma:4.1"
    assert resp["data"]["matched"] == 2  # GT_LOC (name) + 5.0_GT/s (value)


async def test_manage_project_files_copy(env, tmp_path):
    from tests.analysis.test_project_files import _make_project
    mcp, _, _ = env
    xpr = _make_project(tmp_path)
    dest = tmp_path / "copied"
    resp = await _call(mcp, "manage_project_files", {
        "action": "copy", "source": str(xpr), "destination": str(dest),
    })
    assert resp["ok"] is True
    assert Path(resp["data"]["xpr"]).is_file()
    assert (dest / "demo.srcs" / "sources_1" / "new" / "top.v").is_file()
    assert xpr.is_file()
