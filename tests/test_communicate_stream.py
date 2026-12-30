"""Tests for how Communicate.stream() handles the service's responses."""

import asyncio
import contextlib
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any, Optional

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from edge_tts.communicate import Communicate
from edge_tts.exceptions import (
    ConnectionClosedBeforeAudio,
    IncompleteAudio,
    NoAudioReceived,
    UnexpectedResponse,
)


def text_msg(path: str) -> SimpleNamespace:
    return SimpleNamespace(
        type=aiohttp.WSMsgType.TEXT,
        data=f"X-RequestId:abc\r\nPath:{path}\r\n\r\n{{}}",
    )


def audio_msg(data: bytes = b"MP3DATA") -> SimpleNamespace:
    headers = b"X-RequestId:abc\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n"
    return SimpleNamespace(
        type=aiohttp.WSMsgType.BINARY,
        data=len(headers).to_bytes(2, "big") + headers + data,
    )


COMPLETE = [
    text_msg("response"),
    text_msg("turn.start"),
    audio_msg(),
    text_msg("turn.end"),
]
CLOSED_EARLY = [text_msg("response"), text_msg("turn.start")]
TRUNCATED = [text_msg("response"), text_msg("turn.start"), audio_msg()]
NO_AUDIO = [text_msg("response"), text_msg("turn.start"), text_msg("turn.end")]


class FakeWebSocket:
    def __init__(self, messages: list[SimpleNamespace]) -> None:
        self.messages = messages
        # aiohttp reports an abnormal closure when the stream ends without
        # a close frame.
        self.close_code = 1006

    async def __aenter__(self) -> "FakeWebSocket":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def send_str(self, data: str) -> None:
        return None

    def __aiter__(self) -> "FakeWebSocket":
        self._it = iter(self.messages)
        return self

    async def __anext__(self) -> SimpleNamespace:
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration from None


class FakeSession:
    def __init__(self, responses: Iterator[list[SimpleNamespace]]) -> None:
        self.responses = responses

    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def ws_connect(self, *args: Any, **kwargs: Any) -> FakeWebSocket:
        return FakeWebSocket(next(self.responses))


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Make each new connection replay the next list of messages."""

    calls = {"connections": 0}

    def install(*responses: list[SimpleNamespace]) -> dict[str, int]:
        it = iter(responses)

        def counted() -> Iterator[list[SimpleNamespace]]:
            for r in it:
                calls["connections"] += 1
                yield r

        gen = counted()
        monkeypatch.setattr(
            aiohttp,
            "ClientSession",
            lambda *a, **k: FakeSession(gen),
        )
        return calls

    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    install.sleeps = sleeps  # type: ignore[attr-defined]
    return install


async def collect(comm: Communicate) -> bytes:
    audio = b""
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
    return audio


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_complete_response(serve: Any) -> None:
    calls = serve(COMPLETE)
    assert run(collect(Communicate("hi"))) == b"MP3DATA"
    assert calls["connections"] == 1


def test_early_close_is_retried(serve: Any) -> None:
    calls = serve(CLOSED_EARLY, CLOSED_EARLY, COMPLETE)
    assert run(collect(Communicate("hi", retry_delay=0.5))) == b"MP3DATA"
    assert calls["connections"] == 3
    assert serve.sleeps == [0.5, 1.0]


def test_early_close_gives_up_after_max_retries(serve: Any) -> None:
    calls = serve(CLOSED_EARLY, CLOSED_EARLY)
    with pytest.raises(ConnectionClosedBeforeAudio) as exc_info:
        run(collect(Communicate("hi", max_retries=1)))
    assert calls["connections"] == 2
    assert exc_info.value.close_code == 1006
    assert exc_info.value.received == ("response", "turn.start")
    assert "1006" in str(exc_info.value)
    # Existing handlers that catch NoAudioReceived keep working.
    assert isinstance(exc_info.value, NoAudioReceived)


def test_retries_can_be_disabled(serve: Any) -> None:
    calls = serve(CLOSED_EARLY, COMPLETE)
    with pytest.raises(ConnectionClosedBeforeAudio):
        run(collect(Communicate("hi", max_retries=0)))
    assert calls["connections"] == 1


def test_truncated_audio_raises(serve: Any) -> None:
    # Regression test: a close after some audio used to return the
    # truncated audio without an error.
    calls = serve(TRUNCATED, COMPLETE)
    with pytest.raises(IncompleteAudio) as exc_info:
        run(collect(Communicate("hi")))
    assert calls["connections"] == 1
    assert exc_info.value.close_code == 1006


def test_finished_without_audio_is_not_retried(serve: Any) -> None:
    calls = serve(NO_AUDIO, COMPLETE)
    with pytest.raises(NoAudioReceived) as exc_info:
        run(collect(Communicate("hi")))
    assert not isinstance(exc_info.value, ConnectionClosedBeforeAudio)
    assert exc_info.value.close_code is None
    assert exc_info.value.received == ("response", "turn.start", "turn.end")
    assert calls["connections"] == 1


@pytest.mark.parametrize(
    "text", ["", " \r\n\t", "\x0b"], ids=["empty", "whitespace", "control"]
)
def test_blank_text_raises_without_a_request(
    serve: Callable[[list[SimpleNamespace]], dict[str, int]], text: str
) -> None:
    calls = serve(COMPLETE)
    with pytest.raises(NoAudioReceived, match="text is empty"):
        run(collect(Communicate(text)))
    assert calls["connections"] == 0


@pytest.mark.parametrize(
    ("text", "responses"),
    [
        pytest.param("word " * 1000, None, id="long text"),
        pytest.param("hi", [CLOSED_EARLY, COMPLETE], id="retry"),
    ],
)
def test_connector_survives_several_requests(
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    responses: Optional[list[list[SimpleNamespace]]],
) -> None:
    # A local server instead of FakeSession, as the session is what used to
    # close the connector after the first request.
    if responses is None:
        # One complete response per chunk, however many the text splits into.
        chunks = len(list(Communicate(text).texts))
        assert chunks > 1
        responses = [COMPLETE] * chunks
    remaining = iter(responses)

    async def handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        for msg in next(remaining):
            if msg.type == aiohttp.WSMsgType.TEXT:
                await ws.send_str(msg.data)
            else:
                await ws.send_bytes(msg.data)
        await ws.close()
        return ws

    async def scenario() -> bytes:
        app = web.Application()
        app.router.add_get("/", handler)
        async with TestServer(app) as server, aiohttp.TCPConnector() as connector:
            url = f"{server.make_url('/')}?TrustedClientToken=x"
            monkeypatch.setattr("edge_tts.communicate.WSS_URL", url)
            audio = await collect(Communicate(text, connector=connector, retry_delay=0))
            assert not connector.closed
            return audio

    audio = run(scenario())
    assert audio == b"MP3DATA" * responses.count(COMPLETE)
    assert next(remaining, None) is None


def test_stream_sync_stops_when_consumer_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leaving stream_sync() early must cancel the remaining requests
    instead of waiting for the whole text to be synthesized."""
    requests: list[str] = []

    async def fake_stream(self: Communicate) -> Any:
        requests.append("started")
        if len(requests) > 1:
            try:
                await asyncio.sleep(10)  # stands in for a slow request
            except asyncio.CancelledError:
                requests.append("cancelled")
                raise
        yield {"type": "audio", "data": b"MP3DATA"}

    monkeypatch.setattr(Communicate, "_Communicate__stream", fake_stream)
    text = "word " * 2000
    comm = Communicate(text)
    # texts is a generator, so count the chunks on a separate instance
    # to leave comm's untouched.
    assert len(list(Communicate(text).texts)) > 2

    start = time.monotonic()
    # Close the generator explicitly so the test doesn't depend on
    # CPython's refcounting to run its cleanup on break.
    with contextlib.closing(comm.stream_sync()) as chunks:
        for _ in chunks:
            break
    assert time.monotonic() - start < 5
    # The break may land before or during the second request, never after it.
    assert requests in (["started"], ["started", "started", "cancelled"])


def test_stream_sync_producer_does_not_run_ahead_of_consumer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A slow consumer must not let stream_sync() synthesize the whole
    text into memory ahead of it: the queue between the producer thread
    and the consumer is bounded, so the producer waits for room."""
    produced: list[int] = []

    async def fake_stream(self: Communicate) -> Any:
        for i in range(100):
            produced.append(i)
            yield {"type": "audio", "data": bytes([i])}

    monkeypatch.setattr(Communicate, "_Communicate__stream", fake_stream)

    with contextlib.closing(Communicate("hello").stream_sync()) as chunks:
        first = next(chunks)
        # Give the producer every chance to race ahead.
        time.sleep(0.5)
        # One chunk consumed, a bounded queueful waiting, and at most
        # one more in the producer's hand -- nowhere near all 100.
        assert len(produced) <= 20
        received = [first, *chunks]

    assert [chunk["data"][0] for chunk in received] == list(range(100))


def test_stream_sync_break_with_full_queue_does_not_hang(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leaving stream_sync() while the bounded queue is full must still
    stop promptly: the producer and the end-of-stream marker are both
    waiting for room that will never come."""
    produced: list[int] = []

    async def fake_stream(self: Communicate) -> Any:
        for i in range(100):
            produced.append(i)
            yield {"type": "audio", "data": bytes([i])}

    monkeypatch.setattr(Communicate, "_Communicate__stream", fake_stream)

    start = time.monotonic()
    with contextlib.closing(Communicate("hello").stream_sync()) as chunks:
        next(chunks)
        time.sleep(0.5)  # let the queue fill up
    assert time.monotonic() - start < 5
    assert len(produced) < 100


def test_stream_sync_error_arrives_after_queued_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An error raised after more chunks than the queue can hold is
    still delivered, after every chunk queued ahead of it."""

    async def fake_stream(self: Communicate) -> Any:
        for i in range(50):
            yield {"type": "audio", "data": bytes([i])}
        raise RuntimeError("boom")

    monkeypatch.setattr(Communicate, "_Communicate__stream", fake_stream)

    received: list[Any] = []
    with pytest.raises(RuntimeError, match="boom"):
        for chunk in Communicate("hello").stream_sync():
            received.append(chunk)
    assert [chunk["data"][0] for chunk in received] == list(range(50))


def test_stream_closes_connection_when_consumer_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closing stream() early must close the open request right away, not
    leave it for the garbage collector (which may run after the loop ends
    and print "Unclosed client session")."""
    events: list[str] = []

    async def fake_stream(self: Communicate) -> Any:
        try:
            yield {"type": "audio", "data": b"MP3DATA"}
            yield {"type": "audio", "data": b"MP3DATA"}
        finally:
            await asyncio.sleep(0)  # stands in for closing the WebSocket
            events.append("closed")

    monkeypatch.setattr(Communicate, "_Communicate__stream", fake_stream)

    async def scenario() -> None:
        chunks = Communicate("hello").stream()
        async for _ in chunks:
            break
        await chunks.aclose()
        events.append("after aclose")

    run(scenario())
    assert events == ["closed", "after aclose"]


def test_stream_sync_inside_running_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stream_sync() must work when the caller already runs an event loop."""

    async def fake_stream(self: Communicate) -> Any:
        yield {"type": "audio", "data": b"MP3DATA"}

    monkeypatch.setattr(Communicate, "_Communicate__stream", fake_stream)

    async def scenario() -> list[Any]:
        return list(Communicate("hello").stream_sync())

    assert run(scenario()) == [{"type": "audio", "data": b"MP3DATA"}]


def test_save_sync_writes_audio_and_metadata(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """save_sync() writes the audio and boundary metadata like save()."""
    boundary = {"type": "WordBoundary", "offset": 0, "duration": 1, "text": "hi"}

    async def fake_stream(self: Communicate) -> Any:
        yield {"type": "audio", "data": b"MP3DATA"}
        yield boundary

    monkeypatch.setattr(Communicate, "_Communicate__stream", fake_stream)
    audio, metadata = tmp_path / "out.mp3", tmp_path / "out.jsonl"
    Communicate("hello").save_sync(str(audio), str(metadata))

    assert audio.read_bytes() == b"MP3DATA"
    assert metadata.read_text(encoding="utf-8").splitlines() == [
        '{"type": "WordBoundary", "offset": 0, "duration": 1, "text": "hi"}'
    ]


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param(
            b"Path:audio\r\nContent-Type:audio/mpeg\r\nX-RequestId:abc\r\n",
            id="path-first",
        ),
        pytest.param(
            b"X-RequestId:abc\r\nContent-Type:audio/mpeg\r\nPath:audio",
            id="no-trailing-crlf",
        ),
    ],
)
def test_binary_frame_parses_headers_after_length_prefix(
    serve: Callable[[list[SimpleNamespace]], dict[str, int]], headers: bytes
) -> None:
    frame = SimpleNamespace(
        type=aiohttp.WSMsgType.BINARY,
        data=len(headers).to_bytes(2, "big") + headers + b"MP3DATA",
    )
    end_frame = SimpleNamespace(
        type=aiohttp.WSMsgType.BINARY,
        data=len(b"Path:audio\r\n").to_bytes(2, "big") + b"Path:audio\r\n",
    )
    serve([text_msg("response"), frame, end_frame, text_msg("turn.end")])
    assert run(collect(Communicate("hi"))) == b"MP3DATA"


@pytest.mark.parametrize(
    "bad_msg",
    [
        pytest.param(
            SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=b"\x00\x05abc"),
            id="binary-header-equals-total-length",
        ),
        pytest.param(
            SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=b"\x00\x05abcd"),
            id="binary-header-off-by-one",
        ),
        pytest.param(
            SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=b"\x00\x00"),
            id="binary-zero-header-length",
        ),
        pytest.param(
            SimpleNamespace(
                type=aiohttp.WSMsgType.BINARY,
                data=len(b"NotAHeader").to_bytes(2, "big") + b"NotAHeader",
            ),
            id="binary-malformed-header",
        ),
        pytest.param(
            SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data="malformed"),
            id="text-missing-separator",
        ),
        pytest.param(
            SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data="NotAHeader\r\n\r\n{}"),
            id="text-malformed-header",
        ),
    ],
)
def test_malformed_frames_raise_unexpected_response(
    serve: Callable[[list[SimpleNamespace]], dict[str, int]], bad_msg: SimpleNamespace
) -> None:
    serve([bad_msg])
    with pytest.raises(UnexpectedResponse):
        run(collect(Communicate("hi")))
