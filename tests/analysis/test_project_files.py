"""Filesystem copy / move / rename of a synthetic Vivado project cluster."""

from __future__ import annotations

from pathlib import Path

import pytest

from vivado_mcp_unified.analysis.project_files import (
    ProjectFilesError,
    manage_project_files,
    resolve_project,
)

_XPR = """\
<?xml version="1.0" encoding="UTF-8"?>
<Project Version="7" Minor="71" Path="{path}">
  <FileSet Name="sources_1">
    <File Path="$PSRCDIR/sources_1/new/top.v"/>
    <File Path="{srcs}/sources_1/new/top.v"/>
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


def _make_project(root: Path, name: str = "demo") -> Path:
    proj = root / name
    srcs = proj / f"{name}.srcs" / "sources_1" / "new"
    utils = proj / f"{name}.srcs" / "utils_1" / "imports" / "synth_1"
    runs = proj / f"{name}.runs" / "synth_1"
    srcs.mkdir(parents=True)
    utils.mkdir(parents=True)
    runs.mkdir(parents=True)
    (srcs / "top.v").write_text("module top; endmodule\n", encoding="utf-8")
    (utils / "top.dcp").write_bytes(b"DCP")
    (runs / "top.dcp").write_bytes(b"RUN-DCP")
    xpr = proj / f"{name}.xpr"
    xpr.write_text(
        _XPR.format(path=xpr.as_posix(), srcs=(proj / f"{name}.srcs").as_posix()),
        encoding="utf-8",
    )
    return xpr


def test_resolve_project_from_dir_and_xpr(tmp_path: Path):
    xpr = _make_project(tmp_path)
    got_xpr, directory, name = resolve_project(xpr)
    assert got_xpr == xpr.resolve()
    assert name == "demo"
    assert resolve_project(xpr.parent)[0] == got_xpr


def test_copy_rewrites_path_and_keeps_generated(tmp_path: Path):
    xpr = _make_project(tmp_path)
    dest = tmp_path / "copy_demo"
    result = manage_project_files("copy", str(xpr), destination=str(dest))
    new_xpr = Path(result["xpr"])
    assert new_xpr.is_file()
    text = new_xpr.read_text(encoding="utf-8")
    assert new_xpr.as_posix() in text
    assert xpr.as_posix() not in text
    assert (dest / "demo.runs" / "synth_1" / "top.dcp").is_file()
    assert (xpr.parent / "demo.runs" / "synth_1" / "top.dcp").is_file()  # source kept


def test_copy_without_generated_skips_runs(tmp_path: Path):
    xpr = _make_project(tmp_path)
    dest = tmp_path / "slim"
    manage_project_files(
        "copy", str(xpr), destination=str(dest), include_generated=False)
    assert not (dest / "demo.runs").exists()
    assert (dest / "demo.srcs" / "sources_1" / "new" / "top.v").is_file()


def test_copy_dest_name_prefixed_by_source_rewrites_path(tmp_path: Path):
    xpr = _make_project(tmp_path)
    dest = tmp_path / "demo_copy"
    result = manage_project_files("copy", str(xpr), destination=str(dest))
    text = Path(result["xpr"]).read_text(encoding="utf-8")
    assert Path(result["xpr"]).as_posix() in text
    assert "demo_copy_copy" not in text
    assert xpr.as_posix() not in text


def test_copy_rename_siblings(tmp_path: Path):
    xpr = _make_project(tmp_path)
    dest = tmp_path / "other"
    result = manage_project_files(
        "copy", str(xpr), destination=str(dest), new_name="other")
    assert Path(result["xpr"]).name == "other.xpr"
    assert (dest / "other.srcs").is_dir()
    assert not (dest / "demo.xpr").exists()
    text = Path(result["xpr"]).read_text(encoding="utf-8")
    assert "other.srcs" in text
    assert "demo.srcs" not in text


def test_rename_in_place_renames_parent(tmp_path: Path):
    xpr = _make_project(tmp_path)
    result = manage_project_files("rename", str(xpr), new_name="renamed")
    new_xpr = Path(result["xpr"])
    assert new_xpr.name == "renamed.xpr"
    assert new_xpr.parent.name == "renamed"
    assert new_xpr.is_file()
    assert not xpr.exists()


def test_move_relocates_cluster(tmp_path: Path):
    xpr = _make_project(tmp_path)
    dest = tmp_path / "moved"
    result = manage_project_files("move", str(xpr), destination=str(dest))
    assert Path(result["xpr"]).is_file()
    assert not xpr.exists()
    assert not xpr.parent.exists()


def test_copy_refuses_overwrite_without_flag(tmp_path: Path):
    xpr = _make_project(tmp_path)
    dest = tmp_path / "copy_demo"
    manage_project_files("copy", str(xpr), destination=str(dest))
    with pytest.raises(ProjectFilesError) as exc:
        manage_project_files("copy", str(xpr), destination=str(dest))
    assert exc.value.code == "ALREADY_EXISTS"


def test_copy_overwrite_requires_existing_xpr(tmp_path: Path):
    xpr = _make_project(tmp_path)
    dest = tmp_path / "not_a_project"
    dest.mkdir()
    (dest / "notes.txt").write_text("nope", encoding="utf-8")
    with pytest.raises(ProjectFilesError) as exc:
        manage_project_files(
            "copy", str(xpr), destination=str(dest), overwrite=True)
    assert exc.value.code == "ALREADY_EXISTS"


def test_no_delete_action(tmp_path: Path):
    xpr = _make_project(tmp_path)
    with pytest.raises(ProjectFilesError) as exc:
        manage_project_files("delete", str(xpr))
    assert exc.value.code == "INVALID_PARAMS"
