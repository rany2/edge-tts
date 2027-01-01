"""Tests for the networking helpers."""

import asyncio
import os
from typing import Optional

import aiohttp
import pytest

from edge_tts import Communicate
from edge_tts.network import ws_proxy_from_env

PROXY = "http://127.0.0.1:3128"


@pytest.fixture(autouse=True)
def _no_proxy_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"HTTPS_PROXY": PROXY}, PROXY),
        ({"HTTPS_PROXY": PROXY, "NO_PROXY": "tts.invalid"}, None),
        ({"HTTPS_PROXY": PROXY, "WSS_PROXY": "http://127.0.0.1:1"}, None),
        ({"HTTPS_PROXY": "socks5://127.0.0.1:1080"}, None),
        ({"HTTP_PROXY": PROXY}, None),
    ],
    ids=["https", "no_proxy", "wss", "socks", "http"],
)
def test_ws_proxy_from_env(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], expected: Optional[str]
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert ws_proxy_from_env("wss://tts.invalid/v1") == expected


def test_stream_connects_through_https_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[bytes] = []

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        requests.append(await reader.readline())
        writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        writer.close()

    async def scenario() -> None:
        server = await asyncio.start_server(proxy, "127.0.0.1", 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{port}")
            monkeypatch.setattr("edge_tts.communicate.WSS_URL", "wss://tts.invalid/?v")
            with pytest.raises(aiohttp.ClientHttpProxyError):
                async for _ in Communicate("hi").stream():
                    pass

    asyncio.run(scenario())
    assert requests == [b"CONNECT tts.invalid:443 HTTP/1.1\r\n"]
