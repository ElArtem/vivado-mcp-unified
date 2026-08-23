"""Windows spawn helpers: .bat via cmd.exe, process-group flags, Tcl paths."""

from __future__ import annotations

import os
from pathlib import Path

from vivado_mcp_unified.session import session as session_mod


def test_tcl_cli_path_uses_forward_slashes():
    assert session_mod.tcl_cli_path("C:/Users/x/vmcp_wrapper.tcl") == "C:/Users/x/vmcp_wrapper.tcl"
    posix = session_mod.tcl_cli_path(Path("C:/Users/x/a b/log.txt"))
    assert "\\" not in posix
    assert posix.endswith("a b/log.txt")


def test_vivado_spawn_argv_wraps_bat_on_windows():
    exe = r"C:\Xilinx\Vivado\2025.2\bin\vivado.bat"
    argv = session_mod.vivado_spawn_argv(
        exe,
        ["-mode", "batch", "-source", "C:/tmp/wrapper.tcl"],
        platform="win32",
    )
    assert argv[1] == "/c"
    assert "cmd" in Path(argv[0]).name.lower()
    joined = argv[2]
    assert "vivado.bat" in joined
    assert "-mode" in joined
    assert "wrapper.tcl" in joined


def test_vivado_spawn_argv_passthrough_non_bat():
    exe = r"C:\Xilinx\Vivado\2025.2\bin\vivado.exe"
    argv = session_mod.vivado_spawn_argv(exe, ["-mode", "gui"], platform="win32")
    assert argv[0] == exe
    assert argv[1:] == ["-mode", "gui"]


def test_vivado_spawn_argv_passthrough_on_posix():
    exe = "/opt/Xilinx/Vivado/2025.2/bin/vivado"
    argv = session_mod.vivado_spawn_argv(exe, ["-mode", "batch"], platform="linux")
    assert argv == [exe, "-mode", "batch"]


def test_vivado_popen_kwargs_windows_process_group():
    kw = session_mod.vivado_popen_kwargs(platform="win32")
    assert "creationflags" in kw
    assert kw["creationflags"] & session_mod._CREATE_NEW_PROCESS_GROUP
    assert kw["creationflags"] & session_mod._CREATE_BREAKAWAY_FROM_JOB
    assert "start_new_session" not in kw


def test_vivado_popen_kwargs_posix_new_session():
    kw = session_mod.vivado_popen_kwargs(platform="linux")
    assert kw == {"start_new_session": True}


def test_vivado_spawn_argv_honours_comspec(monkeypatch):
    monkeypatch.setenv("COMSPEC", r"C:\Windows\System32\cmd.exe")
    argv = session_mod.vivado_spawn_argv(
        r"D:\AMD\2025.2\Vivado\bin\vivado.bat",
        ["-mode", "gui"],
        platform="win32",
    )
    assert argv[0] == os.environ["COMSPEC"]
