"""Uniform response envelope for all tools.

Every tool returns a JSON string:
    {"ok": true,  "data": {...}, "hint": "..."}        on success
    {"ok": false, "error": {"code", "message"}, "hint": "..."}  on failure

The hint is a short, actionable "what to do next" for the LLM.
"""

from __future__ import annotations

import functools
import json
import logging
from typing import Any

from ..session.session import SessionError
from ..transport import (
    VivadoConnectionError,
    VivadoRemoteError,
    VivadoTimeoutError,
)

log = logging.getLogger("vivado-mcp-unified.tools")


def ok(data: Any, hint: str | None = None) -> str:
    payload: dict = {"ok": True, "data": data}
    if hint:
        payload["hint"] = hint
    return json.dumps(payload, indent=2, ensure_ascii=False)


def fail(code: str, message: str, hint: str | None = None) -> str:
    payload: dict = {"ok": False, "error": {"code": code, "message": message}}
    if hint:
        payload["hint"] = hint
    return json.dumps(payload, indent=2, ensure_ascii=False)


def clip_text(text: str, limit: int = 10_000) -> tuple[str, bool]:
    """Keep head+tail of an oversized string; returns (text, was_truncated)."""
    if len(text) <= limit:
        return text, False
    keep = limit // 2
    omitted = len(text) - 2 * keep
    return (text[:keep] + f"\n... [{omitted} chars truncated] ...\n" + text[-keep:]), True


def tool_errors(func):
    """Convert transport/session exceptions into the error envelope instead of
    letting raw tracebacks reach the LLM."""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs) -> str:
        try:
            return await func(*args, **kwargs)
        except SessionError as exc:
            return fail("SESSION", str(exc))
        except VivadoConnectionError as exc:
            return fail(
                "CONNECTION", str(exc),
                hint="Check session_status; the Vivado side may have exited. "
                     "Use start_session to (re)connect.",
            )
        except VivadoTimeoutError as exc:
            return fail(
                "TIMEOUT", str(exc),
                hint="The command may still be running inside Vivado. "
                     "Do not blindly resend; check state first (session_status / run_tcl with a "
                     "quick query).",
            )
        except VivadoRemoteError as exc:
            return fail(exc.code, exc.message + (f"\n{exc.detail}" if exc.detail else ""))
        except Exception as exc:  # noqa: BLE001
            log.exception("unexpected error in tool %s", func.__name__)
            return fail("INTERNAL", f"{type(exc).__name__}: {exc}")

    return wrapper
