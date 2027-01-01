"""Networking helpers shared by the TTS and voice list clients."""

import ssl
from typing import Any, Optional
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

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


def ws_proxy_from_env(url: str) -> Optional[str]:
    """Return the HTTPS proxy from the environment to use for a wss:// URL.

    With trust_env, aiohttp looks a proxy up by the exact URL scheme, so only
    WSS_PROXY applies to wss://. HTTPS_PROXY and the system proxy on Windows and
    macOS, which has no WebSocket entry, would be ignored. RFC 6455 section 4.1
    recommends the HTTPS proxy when there is no separate one for WebSockets.
    """
    proxies = getproxies()
    proxy = proxies.get("https")
    if (
        proxy is None
        or "wss" in proxies  # aiohttp applies this one itself
        or not proxy.lower().startswith("http://")  # as with trust_env
        or proxy_bypass(urlsplit(url).hostname or "")
    ):
        return None
    return proxy
