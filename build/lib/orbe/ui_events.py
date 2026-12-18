"""Canal mínimo entre el servidor MCP (que actúa) y la interfaz (que lo dibuja): UDP local.

El servidor MCP avisa de cada acción (dónde hace clic, qué escribe) para que la interfaz mueva
el cursor del agente y anime el clic. Si la interfaz no está abierta, los avisos se pierden sin
más: el agente funciona igual.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import socket

ENV_PORT = "ORBE_UI_PORT"
ENV_TOKEN = "ORBE_UI_TOKEN"  # secreto por sesión: la interfaz descarta lo que no lo lleve

_sock: socket.socket | None = None


def emit(kind: str, **data) -> None:
    port = os.environ.get(ENV_PORT)
    if not port:
        return
    global _sock
    if _sock is None:
        _sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        message = {"type": kind, **data, "token": os.environ.get(ENV_TOKEN, "")}
        _sock.sendto(json.dumps(message).encode(), ("127.0.0.1", int(port)))
    except OSError:
        pass


def listener() -> tuple[socket.socket, int, str]:
    """Socket UDP en un puerto libre de localhost, para la interfaz, y el secreto de la sesión."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    return s, s.getsockname()[1], secrets.token_hex(16)


def authentic(message: dict, token: str) -> bool:
    return hmac.compare_digest(str(message.pop("token", "")), token)
