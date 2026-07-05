"""TCP transport to the Vivado TCL plugin (NDJSON protocol).

Ported from newtonsart/vivado-mcp-server (MIT).
"""
from .client import VivadoClient
from .exceptions import (
    VivadoConnectionError,
    VivadoError,
    VivadoProtocolError,
    VivadoRemoteError,
    VivadoTimeoutError,
)

__all__ = [
    "VivadoClient",
    "VivadoError",
    "VivadoConnectionError",
    "VivadoProtocolError",
    "VivadoRemoteError",
    "VivadoTimeoutError",
]
