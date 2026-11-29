"""Networking helpers shared by the TTS and voice list clients."""

import ssl
from typing import Any

import aiohttp
import certifi

SSL_CTX = ssl.create_default_context(cafile=certifi.where())


def ws_receive_timeout(receive_timeout: int) -> dict[str, Any]:
    """Keyword arguments that apply receive_timeout to WebSocket reads.

    Since aiohttp 3.10, ws_connect() replaces the session's sock_read timeout
    with its own receive timeout (None by default) once the connection is
    upgraded, so without this a silent server makes the stream hang forever.
    """
    if hasattr(aiohttp, "ClientWSTimeout"):  # aiohttp >= 3.11
        return {
            "timeout": aiohttp.ClientWSTimeout(
                ws_receive=receive_timeout,
                ws_close=10.0,  # aiohttp's default
            )
        }
    return {"receive_timeout": receive_timeout}
