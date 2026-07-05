"""Install the TCL plugin for attach mode.

`vivado-mcp-unified install`:
    1. copies the bundled TCL plugin to ~/.vivado-mcp-unified/tcl/
    2. adds a guarded block to the user's Vivado_init.tcl so every Vivado
       (GUI or tcl mode) auto-loads the plugin on startup.

The block is idempotent (markers) and safe: loading failure must never break
the user's Vivado, hence the `catch`.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .. import config
from .discovery import vivado_init_tcl_path

MARK_BEGIN = "# >>> vivado-mcp-unified >>>"
MARK_END = "# <<< vivado-mcp-unified <<<"


def installed_tcl_dir() -> Path:
    return config.home_dir() / "tcl"


def _init_block(tcl_dir: Path) -> str:
    entry = (tcl_dir / "vivado_server.tcl").as_posix()
    return (
        f"{MARK_BEGIN}\n"
        f"# Auto-load the vivado-mcp-unified TCP plugin (attach mode).\n"
        f"# Managed block — reinstall with `vivado-mcp-unified install`,\n"
        f"# remove with `vivado-mcp-unified uninstall`.\n"
        f"if {{[catch {{source {{{entry}}}}} vmcpu_err]}} {{\n"
        f"    puts \"WARNING: vivado-mcp-unified plugin failed to load: $vmcpu_err\"\n"
        f"}}\n"
        f"{MARK_END}\n"
    )


def _strip_block(text: str) -> str:
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    inside = False
    for line in lines:
        if line.strip() == MARK_BEGIN:
            inside = True
            continue
        if line.strip() == MARK_END:
            inside = False
            continue
        if not inside:
            out.append(line)
    return "".join(out)


def install(init_tcl: Path | None = None) -> dict:
    """Copy plugin + register in Vivado_init.tcl. Returns a summary dict."""
    tcl_dir = installed_tcl_dir()
    if tcl_dir.exists():
        shutil.rmtree(tcl_dir)
    shutil.copytree(config.bundled_tcl_dir(), tcl_dir)

    init_path = init_tcl or vivado_init_tcl_path()
    init_path.parent.mkdir(parents=True, exist_ok=True)
    existing = init_path.read_text(encoding="utf-8") if init_path.is_file() else ""
    cleaned = _strip_block(existing)
    if cleaned and not cleaned.endswith("\n"):
        cleaned += "\n"
    init_path.write_text(cleaned + _init_block(tcl_dir), encoding="utf-8")
    return {
        "plugin_dir": str(tcl_dir),
        "vivado_init_tcl": str(init_path),
        "note": "Restart Vivado to load the plugin; then attach mode will find it.",
    }


def uninstall(init_tcl: Path | None = None) -> dict:
    init_path = init_tcl or vivado_init_tcl_path()
    removed_block = False
    if init_path.is_file():
        text = init_path.read_text(encoding="utf-8")
        cleaned = _strip_block(text)
        if cleaned != text:
            init_path.write_text(cleaned, encoding="utf-8")
            removed_block = True
    tcl_dir = installed_tcl_dir()
    removed_dir = tcl_dir.exists()
    if removed_dir:
        shutil.rmtree(tcl_dir)
    return {
        "removed_init_block": removed_block,
        "removed_plugin_dir": removed_dir,
        "vivado_init_tcl": str(init_path),
    }
