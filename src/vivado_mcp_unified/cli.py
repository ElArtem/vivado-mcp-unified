"""CLI: vivado-mcp-unified {serve|install|uninstall|doctor}."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vivado-mcp-unified",
        description="Unified Vivado MCP server (TCL plugin transport).",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="run the MCP server on stdio (default)")
    sub.add_parser("install", help="install the TCL plugin into Vivado_init.tcl (attach mode)")
    sub.add_parser("uninstall", help="remove the plugin from Vivado_init.tcl")
    sub.add_parser("doctor", help="check environment: Vivado installs, plugin, live ports")
    args = parser.parse_args(argv)

    command = args.command or "serve"
    if command == "serve":
        from .server import serve
        serve()
        return 0
    if command == "install":
        from .session.installer import install
        print(json.dumps(install(), indent=2, ensure_ascii=False))
        return 0
    if command == "uninstall":
        from .session.installer import uninstall
        print(json.dumps(uninstall(), indent=2, ensure_ascii=False))
        return 0
    if command == "doctor":
        return _doctor()
    parser.error(f"unknown command {command!r}")
    return 2


def _doctor() -> int:
    from . import config
    from .session.discovery import find_vivado_installs, vivado_init_tcl_path
    from .session.installer import MARK_BEGIN, installed_tcl_dir
    from .session.probe import probe_pool

    report: dict = {}

    installs = find_vivado_installs()
    report["vivado_installs"] = [i.as_dict() for i in installs]

    init_tcl = vivado_init_tcl_path()
    plugin_registered = init_tcl.is_file() and MARK_BEGIN in init_tcl.read_text(encoding="utf-8")
    report["vivado_init_tcl"] = {
        "path": str(init_tcl),
        "plugin_registered": plugin_registered,
        "plugin_dir_exists": installed_tcl_dir().is_dir(),
    }

    alive = asyncio.run(probe_pool(config.HOST))
    report["live_plugins"] = [
        {"port": r.port, "vivado_version": r.vivado_version} for r in alive
    ]
    report["port_pool"] = f"{config.port_pool()[0]}..{config.port_pool()[-1]}"

    problems: list[str] = []
    if not installs:
        problems.append("No Vivado installation found (set VMCPU_VIVADO).")
    if not plugin_registered:
        problems.append("Plugin not registered in Vivado_init.tcl — attach mode needs "
                        "`vivado-mcp-unified install` (spawn modes work regardless).")
    report["problems"] = problems

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if not installs else 0


if __name__ == "__main__":
    sys.exit(main())
