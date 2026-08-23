"""Discovery of installed Vivado versions.

Search order:
    1. VMCPU_VIVADO env override (single explicit path)
    2. `vivado` on PATH
    3. Well-known install roots:
         Linux:   ~/AMD/<ver>/Vivado, /opt/Xilinx/Vivado/<ver>, /tools/Xilinx/Vivado/<ver>,
                  ~/Xilinx/Vivado/<ver>
         Windows: C:/Xilinx/Vivado/<ver>, C:/AMD/Vivado/<ver>
                  AMD 2024.x+ unified: C:/Xilinx/<ver>/Vivado, C:/AMD/<ver>/Vivado
                  and C:/AMDDesignTools/<ver>/Vivado, C:/XilinxDesignTools/<ver>/Vivado
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import config

_VERSION_RE = re.compile(r"(\d{4}\.\d)")


@dataclass
class VivadoInstall:
    version: str        # e.g. "2025.2", or "unknown"
    executable: str     # absolute path to vivado / vivado.bat
    source: str         # "env" | "path" | "scan"

    def as_dict(self) -> dict:
        return {"version": self.version, "executable": self.executable, "source": self.source}


def _exe_name() -> str:
    return "vivado.bat" if sys.platform == "win32" else "vivado"


def _version_from_path(path: Path) -> str:
    m = _VERSION_RE.search(str(path))
    return m.group(1) if m else "unknown"


def _windows_vendor_roots() -> list[Path]:
    return [
        Path("C:/Xilinx"),
        Path("C:/AMD"),
        Path("C:/AMDDesignTools"),
        Path("C:/XilinxDesignTools"),
    ]


def _collect_install_dirs(vendor_roots: list[Path]) -> list[Path]:
    """Collect Vivado version directories under vendor roots.

    Layouts:
      <vendor>/Vivado/<ver>     classic (C:/Xilinx/Vivado/2023.2)
      <vendor>/<ver>/Vivado     AMD 2024.x+ unified (C:/AMD/2025.2/Vivado)
    """
    found: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key in seen:
            return
        seen.add(key)
        found.append(path)

    for vendor in vendor_roots:
        if not vendor.is_dir():
            continue
        classic = vendor / "Vivado"
        if classic.is_dir():
            for child in classic.iterdir():
                if child.is_dir():
                    add(child)
        for child in vendor.iterdir():
            if child.is_dir() and _VERSION_RE.search(child.name):
                vivado = child / "Vivado"
                if vivado.is_dir():
                    add(vivado)
    return found


def _scan_roots() -> list[Path]:
    home = Path.home()
    if sys.platform == "win32":
        return _collect_install_dirs(_windows_vendor_roots())
    candidates: list[Path] = []
    # ~/AMD/<ver>/Vivado layout (2024.x+ AMD unified installer)
    amd = home / "AMD"
    if amd.is_dir():
        candidates += [d / "Vivado" for d in amd.iterdir() if (d / "Vivado").is_dir()]
    for root in (Path("/opt/Xilinx/Vivado"), Path("/tools/Xilinx/Vivado"),
                 home / "Xilinx" / "Vivado"):
        if root.is_dir():
            candidates += [d for d in root.iterdir() if d.is_dir()]
    return candidates


def find_vivado_installs() -> list[VivadoInstall]:
    """Return all discovered Vivado installs, most preferred first, deduplicated."""
    installs: list[VivadoInstall] = []
    seen: set[str] = set()

    def add(exe: Path, source: str) -> None:
        try:
            resolved = str(exe.resolve())
        except OSError:
            return
        if resolved in seen or not exe.is_file():
            return
        seen.add(resolved)
        installs.append(VivadoInstall(_version_from_path(exe), resolved, source))

    if config.VIVADO_OVERRIDE:
        add(Path(config.VIVADO_OVERRIDE), "env")

    which = shutil.which(_exe_name())
    if which:
        add(Path(which), "path")

    for root in _scan_roots():
        add(root / "bin" / _exe_name(), "scan")

    # Newest version first within equal source preference
    order = {"env": 0, "path": 1, "scan": 2}
    installs.sort(key=lambda i: (order[i.source], [-int(x) for x in i.version.split(".")]
                                 if i.version != "unknown" else [0]))
    return installs


def default_vivado() -> str | None:
    """Best available vivado executable, or None if nothing found."""
    installs = find_vivado_installs()
    return installs[0].executable if installs else None


def vivado_init_tcl_path() -> Path:
    """Location of the user Vivado_init.tcl that Vivado sources on startup."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
        return Path(appdata) / "Xilinx" / "Vivado" / "Vivado_init.tcl"
    return Path.home() / ".Xilinx" / "Vivado" / "Vivado_init.tcl"
