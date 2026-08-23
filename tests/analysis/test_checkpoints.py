"""Offline DCP list/clean against a synthetic project."""

from __future__ import annotations

import re
from pathlib import Path

from vivado_mcp_unified.analysis.checkpoints import clean_checkpoints, list_checkpoints

_XPR = """\
<?xml version="1.0" encoding="UTF-8"?>
<Project Version="7" Minor="71" Path="{path}">
  <FileSet Name="utils_1" Type="Utils">
    <File Path="$PSRCDIR/utils_1/imports/synth_1/top.dcp">
      <FileInfo>
        <Attr Name="AutoDcp" Val="1"/>
      </FileInfo>
    </File>
  </FileSet>
  <Runs>
    <Run Id="synth_1" AutoIncrementalCheckpoint="true" IncrementalCheckpoint="$PSRCDIR/utils_1/imports/synth_1/top.dcp"/>
  </Runs>
</Project>
"""


def _make_project(root: Path, *, with_incr_dcp: bool = True) -> Path:
    name = "demo"
    proj = root / name
    utils = proj / f"{name}.srcs" / "utils_1" / "imports" / "synth_1"
    runs = proj / f"{name}.runs" / "synth_1"
    utils.mkdir(parents=True)
    runs.mkdir(parents=True)
    if with_incr_dcp:
        (utils / "top.dcp").write_bytes(b"INCR")
    (runs / "top.dcp").write_bytes(b"RUN")
    xpr = proj / f"{name}.xpr"
    xpr.write_text(_XPR.format(path=xpr.as_posix()), encoding="utf-8")
    (runs / "gen_run.xml").write_text(
        '<GenRun Id="synth_1" LaunchIncrCheckpoint="$PSRCDIR/utils_1/imports/synth_1/top.dcp"/>\n',
        encoding="utf-8",
    )
    return xpr


def test_list_finds_files_and_xpr_refs(tmp_path: Path):
    xpr = _make_project(tmp_path)
    data = list_checkpoints(str(xpr))
    assert data["file_count"] == 2
    kinds = {f["kind"] for f in data["files"]}
    assert "incremental" in kinds
    assert "run" in kinds
    assert data["missing_count"] == 0
    assert data["auto_incremental"] is True


def test_list_reports_missing_incremental(tmp_path: Path):
    xpr = _make_project(tmp_path, with_incr_dcp=False)
    data = list_checkpoints(str(xpr))
    assert data["missing_count"] >= 1
    assert any(not r["present"] for r in data["xpr_refs"])


def test_clean_incremental_keeps_run_dcp(tmp_path: Path):
    xpr = _make_project(tmp_path)
    result = clean_checkpoints(str(xpr), scope="incremental")
    assert result["deleted_count"] >= 1
    assert result["xpr_stripped"] is True
    text = xpr.read_text(encoding="utf-8")
    assert not re.search(r'(?<![A-Za-z])IncrementalCheckpoint=', text)
    assert 'AutoIncrementalCheckpoint="false"' in text
    assert "<File Path=" not in text or ".dcp" not in text
    run_dcp = xpr.parent / "demo.runs" / "synth_1" / "top.dcp"
    assert run_dcp.is_file()
    gen = (xpr.parent / "demo.runs" / "synth_1" / "gen_run.xml").read_text(encoding="utf-8")
    assert "LaunchIncrCheckpoint" not in gen


def test_clean_dry_run_does_not_delete(tmp_path: Path):
    xpr = _make_project(tmp_path)
    incr = xpr.parent / "demo.srcs" / "utils_1" / "imports" / "synth_1" / "top.dcp"
    result = clean_checkpoints(str(xpr), scope="incremental", dry_run=True)
    assert result["dry_run"] is True
    assert incr.is_file()
    assert "IncrementalCheckpoint=" in xpr.read_text(encoding="utf-8")


def test_clean_all_removes_run_dcp(tmp_path: Path):
    xpr = _make_project(tmp_path)
    clean_checkpoints(str(xpr), scope="all")
    assert not (xpr.parent / "demo.runs" / "synth_1" / "top.dcp").exists()
    assert not (xpr.parent / "demo.srcs" / "utils_1" / "imports" / "synth_1" / "top.dcp").exists()
