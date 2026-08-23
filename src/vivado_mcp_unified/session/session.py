"""A single Vivado session: connection modes attach / gui / headless.

attach   — connect to a Vivado the user already runs (plugin loaded via
           Vivado_init.tcl, see installer.py). We never kill that process.
gui      — spawn `vivado -mode gui -source <wrapper.tcl>`: visible Vivado,
           the agent's actions can be watched by the user.
headless — spawn `vivado -mode batch -source <wrapper.tcl>` where the wrapper
           sources the plugin and parks in `vwait` so the TCL event loop keeps
           serving TCP. Fully automatic use / CI.

In every mode the transport is identical: the NDJSON TCL plugin over TCP.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from typing import Literal

from .. import config
from ..transport import VivadoClient, VivadoError
from .probe import probe_port

log = logging.getLogger("vivado-mcp-unified.session")

SessionMode = Literal["attach", "gui", "headless"]
VALID_MODES: tuple[str, ...] = ("attach", "gui", "headless")


class SessionError(Exception):
    """Session lifecycle error with an actionable message."""


# Windows CreateProcess flags (constants are missing from subprocess on POSIX).
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
_CREATE_BREAKAWAY_FROM_JOB = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def tcl_cli_path(path: Path | str) -> str:
    """Forward-slash path for Vivado Tcl (`-source` / `-log` / `source`)."""
    return Path(path).as_posix()


def vivado_spawn_argv(exe: str, args: list[str], *, platform: str | None = None) -> list[str]:
    """Argv for CreateProcess. Windows cannot exec `.bat`/`.cmd` directly."""
    plat = sys.platform if platform is None else platform
    argv = [exe, *args]
    if plat == "win32" and Path(exe).suffix.lower() in {".bat", ".cmd"}:
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return [comspec, "/c", subprocess.list2cmdline(argv)]
    return argv


def vivado_popen_kwargs(*, platform: str | None = None) -> dict:
    """Popen kwargs so a spawned Vivado survives MCP job teardown on Windows."""
    plat = sys.platform if platform is None else platform
    if plat == "win32":
        return {
            "creationflags": _CREATE_NEW_PROCESS_GROUP | _CREATE_BREAKAWAY_FROM_JOB,
        }
    return {"start_new_session": True}


async def _create_vivado_process(argv: list[str], **common):
    extra = vivado_popen_kwargs()
    try:
        return await asyncio.create_subprocess_exec(*argv, **common, **extra)
    except OSError:
        flags = extra.get("creationflags", 0)
        if sys.platform == "win32" and flags & _CREATE_BREAKAWAY_FROM_JOB:
            log.warning("CREATE_BREAKAWAY_FROM_JOB rejected; retrying without it")
            extra = {"creationflags": _CREATE_NEW_PROCESS_GROUP}
            return await asyncio.create_subprocess_exec(*argv, **common, **extra)
        raise


async def _kill_process_tree(proc: asyncio.subprocess.Process, *, force: bool) -> None:
    """Stop a spawned Vivado. On Windows the Popen pid is often cmd.exe wrapping vivado.bat."""
    if proc.returncode is not None:
        return
    if sys.platform == "win32":
        args = ["taskkill", "/T", "/PID", str(proc.pid)]
        if force:
            args.insert(1, "/F")
        await asyncio.to_thread(
            subprocess.run,
            args,
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
        )
        return
    if force:
        proc.kill()
    else:
        proc.terminate()


def _find_free_port(host: str, candidates: list[int], busy: set[int]) -> int:
    for port in candidates:
        if port in busy:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
            return port
    raise SessionError(
        f"No free port in pool {candidates[0]}..{candidates[-1]}. "
        "Stop unused sessions or enlarge VMCPU_PORT_POOL_SIZE."
    )


class VivadoSession:
    def __init__(
        self,
        session_id: str,
        mode: SessionMode,
        *,
        host: str = config.HOST,
        port: int | None = None,
        vivado_exe: str | None = None,
    ) -> None:
        if mode not in VALID_MODES:
            raise SessionError(f"Unknown mode {mode!r}; expected one of {VALID_MODES}")
        self.session_id = session_id
        self.mode: SessionMode = mode
        self.host = host
        self.port = port  # resolved during start()
        self.vivado_exe = vivado_exe
        self.client: VivadoClient | None = None
        self.proc: asyncio.subprocess.Process | None = None
        self.state: str = "created"  # created | starting | ready | dead | stopped
        self.created_at = time.time()
        self.vivado_version = ""
        self.workdir: Path | None = None
        self.last_error = ""
        # Push notifications from the plugin (run_complete, run_failed, ...).
        self.events: deque[dict] = deque(maxlen=100)

    # ------------------------------------------------------------------ start
    async def start(self, busy_ports: set[int] | None = None) -> None:
        self.state = "starting"
        try:
            if self.mode == "attach":
                await self._start_attach()
            else:
                await self._start_spawn(busy_ports or set())
            self.state = "ready"
        except Exception as exc:
            self.state = "dead"
            self.last_error = str(exc)
            await self._cleanup_failed_start()
            raise

    async def _start_attach(self) -> None:
        # If no explicit port: scan the pool and attach to the first live plugin.
        if self.port is None:
            for candidate in config.port_pool():
                result = await probe_port(self.host, candidate)
                if result.alive:
                    self.port = candidate
                    self.vivado_version = result.vivado_version
                    break
            if self.port is None:
                raise SessionError(
                    "No running Vivado with the vmcp plugin found on ports "
                    f"{config.port_pool()[0]}..{config.port_pool()[-1]}. "
                    "Either start Vivado (plugin auto-loads if `vivado-mcp-unified install` "
                    "was run), or use mode='gui'/'headless' to spawn one."
                )
        else:
            result = await probe_port(self.host, self.port)
            if not result.alive:
                raise SessionError(
                    f"Port {self.port} did not answer a vmcp ping ({result.detail}). "
                    "Is Vivado running with the plugin loaded?"
                )
            self.vivado_version = result.vivado_version
        await self._connect_client()

    async def _start_spawn(self, busy_ports: set[int]) -> None:
        exe = self.vivado_exe
        if not exe:
            from .discovery import default_vivado
            exe = default_vivado()
        if not exe or not Path(exe).is_file():
            raise SessionError(
                "Vivado executable not found. Pass vivado_path explicitly, set "
                "VMCPU_VIVADO, or install Vivado in a standard location."
            )
        self.vivado_exe = exe

        if self.port is None:
            self.port = _find_free_port(self.host, config.port_pool(), busy_ports)

        self.workdir = config.sessions_dir() / self.session_id
        self.workdir.mkdir(parents=True, exist_ok=True)
        wrapper = self._write_wrapper_tcl()

        env = dict(os.environ)
        env["VMCP_PORT"] = str(self.port)
        env["VMCP_HOST"] = self.host
        env["VMCP_LOGFILE"] = tcl_cli_path(self.workdir / "vmcp.log")

        vivado_mode = "gui" if self.mode == "gui" else "batch"
        cmd = vivado_spawn_argv(exe, [
            "-mode", vivado_mode,
            "-source", tcl_cli_path(wrapper),
            "-nojournal", "-log", tcl_cli_path(self.workdir / "vivado.log"),
        ])
        log.info("spawning session %s: %s (port %d)", self.session_id, " ".join(cmd), self.port)
        self.proc = await _create_vivado_process(
            cmd,
            cwd=str(self.workdir),
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

        ready_timeout = (
            config.SPAWN_READY_TIMEOUT_GUI if self.mode == "gui"
            else config.SPAWN_READY_TIMEOUT_HEADLESS
        )
        await self._wait_ready(ready_timeout)
        await self._connect_client()

    def _write_wrapper_tcl(self) -> Path:
        """Wrapper sourced by the spawned Vivado: load plugin, keep batch alive."""
        assert self.workdir is not None
        plugin_entry = config.bundled_tcl_dir() / "vivado_server.tcl"
        if not plugin_entry.is_file():
            raise SessionError(f"Bundled TCL plugin missing: {plugin_entry}")
        lines = [
            "# generated by vivado-mcp-unified — do not edit",
            f"source {{{plugin_entry.as_posix()}}}",
        ]
        if self.mode == "headless":
            # In batch mode the script would end and Vivado would exit;
            # vwait parks in the event loop so the TCP server keeps serving.
            lines += [
                'puts "vmcp-unified: headless keepalive, port $::vmcp::core::port"',
                "vwait forever",
            ]
        wrapper = self.workdir / "vmcp_wrapper.tcl"
        wrapper.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return wrapper

    async def _wait_ready(self, timeout: float) -> None:
        assert self.proc is not None and self.port is not None
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if self.proc.returncode is not None:
                raise SessionError(
                    f"Vivado exited with code {self.proc.returncode} before the plugin "
                    f"came up. See logs in {self.workdir}"
                )
            result = await probe_port(self.host, self.port)
            if result.alive:
                self.vivado_version = result.vivado_version
                return
            await asyncio.sleep(config.SPAWN_POLL_INTERVAL)
        raise SessionError(
            f"Vivado did not open port {self.port} within {timeout:.0f}s. "
            f"See logs in {self.workdir}"
        )

    async def _connect_client(self) -> None:
        assert self.port is not None
        self.client = VivadoClient(
            host=self.host, port=self.port,
            reconnect_initial_delay=0.5,
            reconnect_max_delay=5.0,
            reconnect_max_attempts=3,
        )
        self.client.add_notification_handler(self._on_notification)
        await self.client.connect()

    def _on_notification(self, event: str, data: dict) -> None:
        self.events.append({"ts": time.time(), "event": event, "data": data})

    async def _cleanup_failed_start(self) -> None:
        if self.client is not None:
            await self.client.close()
            self.client = None
        if self.proc is not None and self.proc.returncode is None:
            await _kill_process_tree(self.proc, force=False)
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=10)
            except asyncio.TimeoutError:
                await _kill_process_tree(self.proc, force=True)
                try:
                    await asyncio.wait_for(self.proc.wait(), timeout=5)
                except asyncio.TimeoutError:
                    self.proc.kill()

    # ------------------------------------------------------------------ runtime
    @property
    def is_spawned(self) -> bool:
        return self.mode in ("gui", "headless")

    async def send_command(self, command: str, params: dict | None = None,
                           *, timeout: float | None = None) -> dict:
        if self.client is None:
            raise SessionError(f"Session {self.session_id!r} is not connected")
        return await self.client.send_command(
            command, params or {},
            timeout=timeout if timeout is not None else config.timeout_for(command),
        )

    async def health_check(self) -> dict:
        """Real request round-trip; a live socket alone proves nothing."""
        info: dict = {"session_id": self.session_id, "mode": self.mode,
                      "host": self.host, "port": self.port, "state": self.state}
        if self.is_spawned and self.proc is not None and self.proc.returncode is not None:
            self.state = info["state"] = "dead"
            info["detail"] = f"Vivado process exited with code {self.proc.returncode}"
            return info
        try:
            data = await self.send_command("ping", timeout=config.timeout_for("ping"))
            info["ping"] = "ok"
            info["vivado_version"] = data.get("vivado_version", self.vivado_version)
        except (VivadoError, SessionError) as exc:
            self.state = info["state"] = "dead"
            info["ping"] = "failed"
            info["detail"] = str(exc)
        return info

    # ------------------------------------------------------------------ stop
    async def stop(self) -> None:
        """Disconnect; additionally shut Vivado down if we spawned it."""
        if self.is_spawned and self.client is not None and self.client.connected:
            try:
                # Graceful: let Vivado close projects and flush logs.
                await self.client.send_command("run_tcl", {"expr": "exit"}, timeout=5.0)
            except VivadoError:
                pass  # exit tears the socket down mid-reply; that's expected
        if self.client is not None:
            await self.client.close()
            self.client = None
        if self.is_spawned and self.proc is not None:
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=15)
            except asyncio.TimeoutError:
                log.warning("session %s: Vivado did not exit gracefully, terminating",
                            self.session_id)
                await _kill_process_tree(self.proc, force=False)
                try:
                    await asyncio.wait_for(self.proc.wait(), timeout=10)
                except asyncio.TimeoutError:
                    await _kill_process_tree(self.proc, force=True)
                    try:
                        await asyncio.wait_for(self.proc.wait(), timeout=5)
                    except asyncio.TimeoutError:
                        self.proc.kill()
            self.proc = None
        self.state = "stopped"

    # ------------------------------------------------------------------ info
    def status_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "mode": self.mode,
            "state": self.state,
            "host": self.host,
            "port": self.port,
            "vivado_version": self.vivado_version,
            "vivado_exe": self.vivado_exe,
            "pid": self.proc.pid if self.proc else None,
            "workdir": str(self.workdir) if self.workdir else None,
            "created_at": self.created_at,
            "last_error": self.last_error,
        }
