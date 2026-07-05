"""SessionManager: named Vivado sessions with a "current" default.

Most tool calls omit session_id; they operate on the current session. Multiple
sessions (e.g. an attach to the user's GUI plus a headless worker) are
supported and addressed by id.
"""

from __future__ import annotations

import asyncio
import logging
import re

from .. import config
from .probe import probe_pool
from .session import SessionError, SessionMode, VivadoSession

log = logging.getLogger("vivado-mcp-unified.manager")

_SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]{1,64}$")


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, VivadoSession] = {}
        self._current_id: str | None = None
        self._lock = asyncio.Lock()
        self._auto_counter = 0

    # ------------------------------------------------------------------ create
    async def start_session(
        self,
        mode: SessionMode = "attach",
        session_id: str | None = None,
        *,
        vivado_path: str | None = None,
        port: int | None = None,
        host: str = config.HOST,
    ) -> VivadoSession:
        async with self._lock:
            if session_id is None:
                self._auto_counter += 1
                session_id = f"{mode}-{self._auto_counter}"
            if not _SESSION_ID_RE.match(session_id):
                raise SessionError(
                    f"Invalid session_id {session_id!r}: use letters, digits, '_', '-' (1-64 chars)"
                )
            existing = self._sessions.get(session_id)
            if existing is not None and existing.state in ("starting", "ready"):
                raise SessionError(
                    f"Session {session_id!r} already exists (state={existing.state}). "
                    "Stop it first or pick another id."
                )

            session = VivadoSession(
                session_id, mode, host=host, port=port, vivado_exe=vivado_path,
            )
            busy = {s.port for s in self._sessions.values()
                    if s.port is not None and s.state in ("starting", "ready")}
            # Register before start so concurrent calls see the reserved id.
            self._sessions[session_id] = session
            try:
                await session.start(busy_ports=busy)
            except Exception:
                self._sessions.pop(session_id, None)
                raise
            self._current_id = session_id
            log.info("session %s ready (mode=%s port=%s)", session_id, mode, session.port)
            return session

    # ------------------------------------------------------------------ access
    def get(self, session_id: str | None = None) -> VivadoSession:
        """Resolve a session: explicit id, else the current one."""
        if session_id is not None:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionError(
                    f"No session {session_id!r}. Active: {list(self._sessions) or 'none'}. "
                    "Use start_session first."
                )
            return session
        if self._current_id and self._current_id in self._sessions:
            return self._sessions[self._current_id]
        ready = [s for s in self._sessions.values() if s.state == "ready"]
        if len(ready) == 1:
            return ready[0]
        if not self._sessions:
            raise SessionError(
                "No active session. Call start_session (mode='attach' for a running "
                "Vivado, 'gui' or 'headless' to launch one)."
            )
        raise SessionError(
            f"Multiple sessions active ({list(self._sessions)}); pass session_id explicitly."
        )

    def set_current(self, session_id: str) -> None:
        if session_id not in self._sessions:
            raise SessionError(f"No session {session_id!r}")
        self._current_id = session_id

    @property
    def current_id(self) -> str | None:
        return self._current_id

    # ------------------------------------------------------------------ listing
    async def list_sessions(self, probe_external: bool = True) -> dict:
        """Managed sessions + (optionally) external attachable Vivados in the pool."""
        managed = [s.status_dict() for s in self._sessions.values()]
        result: dict = {"sessions": managed, "current": self._current_id}
        if probe_external:
            known_ports = {s.port for s in self._sessions.values() if s.port is not None}
            alive = await probe_pool(config.HOST)
            result["external_attachable"] = [
                {"port": r.port, "vivado_version": r.vivado_version}
                for r in alive if r.port not in known_ports
            ]
        return result

    # ------------------------------------------------------------------ stop
    async def stop_session(self, session_id: str | None = None) -> dict:
        session = self.get(session_id)
        await session.stop()
        self._sessions.pop(session.session_id, None)
        if self._current_id == session.session_id:
            self._current_id = next(iter(self._sessions), None)
        return {"stopped": session.session_id, "mode": session.mode}

    async def shutdown(self) -> None:
        """Stop spawned sessions; attach sessions only disconnect (never kill
        a Vivado the user started)."""
        for session in list(self._sessions.values()):
            try:
                await session.stop()
            except Exception:  # noqa: BLE001
                log.exception("error stopping session %s", session.session_id)
        self._sessions.clear()
        self._current_id = None
