"""UART layer: pyserial connections, independent from Vivado sessions.

See manager.py for SerialManager (named connections + a "current" default,
mirroring session.manager.SessionManager).
"""

from __future__ import annotations

from .manager import SerialConnection, SerialError, SerialManager

__all__ = ["SerialConnection", "SerialError", "SerialManager"]
