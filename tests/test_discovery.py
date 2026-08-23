"""Vivado discovery: classic and AMD 2024.x+ unified Windows layouts."""

from __future__ import annotations

import shutil
from pathlib import Path

from vivado_mcp_unified.session import discovery


def test_collect_install_dirs_design_tools_layout(tmp_path: Path):
    """Windows AMD 2025.x often installs to C:/AMDDesignTools/<ver>/Vivado."""
    vendor = tmp_path / "AMDDesignTools"
    (vendor / "2025.2" / "Vivado" / "bin").mkdir(parents=True)
    dirs = discovery._collect_install_dirs([vendor])
    assert any(p.as_posix().endswith("2025.2/Vivado") for p in dirs)


def test_collect_install_dirs_classic_and_unified(tmp_path: Path):
    vendor = tmp_path / "Xilinx"
    (vendor / "Vivado" / "2023.2" / "bin").mkdir(parents=True)
    (vendor / "2025.2" / "Vivado" / "bin").mkdir(parents=True)
    (vendor / "Downloads").mkdir()

    dirs = discovery._collect_install_dirs([vendor])
    posix = {p.as_posix() for p in dirs}
    assert any(p.endswith("Vivado/2023.2") for p in posix)
    assert any(p.endswith("2025.2/Vivado") for p in posix)
    assert not any(p.endswith("Downloads") for p in posix)


def test_collect_install_dirs_skips_missing_vendor(tmp_path: Path):
    assert discovery._collect_install_dirs([tmp_path / "nope"]) == []


def test_find_vivado_installs_unified_layout(tmp_path: Path, monkeypatch):
    vendor = tmp_path / "AMD"
    bat = vendor / "2025.2" / "Vivado" / "bin" / "vivado.bat"
    bat.parent.mkdir(parents=True)
    bat.write_text("@echo off\n", encoding="utf-8")

    monkeypatch.setattr(discovery, "_scan_roots", lambda: [vendor / "2025.2" / "Vivado"])
    monkeypatch.setattr(discovery, "_exe_name", lambda: "vivado.bat")
    monkeypatch.setattr(discovery.config, "VIVADO_OVERRIDE", "")
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    installs = discovery.find_vivado_installs()
    assert len(installs) == 1
    assert installs[0].version == "2025.2"
    assert installs[0].source == "scan"
    assert installs[0].executable.endswith("vivado.bat")


def test_find_vivado_installs_env_override_wins(tmp_path: Path, monkeypatch):
    exe = tmp_path / "vivado.bat"
    exe.write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setattr(discovery.config, "VIVADO_OVERRIDE", str(exe))
    monkeypatch.setattr(discovery, "_scan_roots", lambda: [])
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    installs = discovery.find_vivado_installs()
    assert installs[0].source == "env"
    assert Path(installs[0].executable) == exe.resolve()
