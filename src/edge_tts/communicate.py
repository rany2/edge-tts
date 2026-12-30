"""Communicate with the service. Only the Communicate class should be used by
end-users."""

import asyncio
import concurrent.futures
import json
import math
import threading
from collections.abc import AsyncGenerator, Callable, Generator, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from io import TextIOWrapper
from queue import Full, Queue
from typing import Optional, Union
from xml.sax.saxutils import escape, unescape

import aiohttp
from typing_extensions import Literal

from .config import TTSConfig
from .constants import (
    DEFAULT_VOICE,
    MP3_BITRATE_BPS,
    SEC_MS_GEC_VERSION,
    TICKS_PER_SECOND,
    TROUBLESHOOTING_URL,
    WSS_HEADERS,
    WSS_URL,
)
from .drm import DRM
from .exceptions import (
    ConnectionClosedBeforeAudio,
    IncompleteAudio,
    NoAudioReceived,
    UnexpectedResponse,
    UnknownResponse,
    WebSocketError,
)
from .network import SSL_CTX, ws_receive_timeout
from .protocol import (
    connect_id,
    date_to_string,
    mkssml,
    parse_binary_message,
    parse_text_message,
    ssml_headers_plus_data,
)
from .text import remove_incompatible_characters, split_text_by_byte_length
from .typing import CommunicateState, TTSChunk


def check_response(
    received: tuple[str, ...],
    *,
    turn_ended: bool,
    audio_was_received: bool,
    close_code: Optional[int],
) -> None:
    """Raise if a turn with the service ended without complete audio."""
    if not turn_ended:
        details = (
            f"close code {close_code}, received: "
            f"{', '.join(received) if received else 'nothing'}"
        )
        if audio_was_received:
            raise IncompleteAudio(
                "The service closed the connection before it finished "
                f"sending the audio, so the audio is truncated ({details}). "
                f"See {TROUBLESHOOTING_URL}",
                close_code=close_code,
                received=received,
            )
        raise ConnectionClosedBeforeAudio(
            "The service closed the connection before sending any audio "
            f"({details}). This is usually a temporary problem with the "
            "voice on the service side, or rate limiting or blocking of "
            "your IP address; try again later, or use a different voice "
            f"or network. See {TROUBLESHOOTING_URL}",
            close_code=close_code,
            received=received,
        )
    if not audio_was_received:
        raise NoAudioReceived(
            "The service finished the request without sending any audio. "
            "The voice may not be able to speak this text (for example, "
            "characters it can't pronounce) or may be unavailable. "
            f"See {TROUBLESHOOTING_URL}",
            received=received,
        )


class Communicate:
    """
    Communicate with the service.

    If a connector is passed in, it is left open after streaming and the
    caller is responsible for closing it.
    """

    # pylint: disable=too-many-arguments
    def __init__(  # noqa: PLR0913
        self,
        text: str,
        voice: str = DEFAULT_VOICE,
        *,
        rate: str = "+0%",
        volume: str = "+0%",
        pitch: str = "+0Hz",
        boundary: Literal["WordBoundary", "SentenceBoundary"] = "SentenceBoundary",
        connector: Optional[aiohttp.BaseConnector] = None,
        proxy: Optional[str] = None,
        connect_timeout: int = 10,
        receive_timeout: int = 60,
        max_retries: int = 2,
        retry_delay: float = 1.0,
    ):
        # Validate TTS settings and store the TTSConfig object.
        self.tts_config = TTSConfig(voice, rate, volume, pitch, boundary)

        # Validate the text parameter.
        if not isinstance(text, str):
            raise TypeError("text must be str")

        # Split the text into multiple strings and store them.
        self.texts = split_text_by_byte_length(
            escape(remove_incompatible_characters(text)),
            4096,
        )

        # Validate the proxy parameter.
        if proxy is not None and not isinstance(proxy, str):
            raise TypeError("proxy must be str")
        self.proxy: Optional[str] = proxy

        # Validate the timeout parameters.
        for name, value in (
            ("connect_timeout", connect_timeout),
            ("receive_timeout", receive_timeout),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise TypeError(f"{name} must be a positive int")
        self.session_timeout = aiohttp.ClientTimeout(
            total=None,
            connect=None,
            sock_connect=connect_timeout,
            sock_read=receive_timeout,
        )
        self.receive_timeout: int = receive_timeout

        # Validate the connector parameter.
        if connector is not None and not isinstance(connector, aiohttp.BaseConnector):
            raise TypeError("connector must be aiohttp.BaseConnector")
        self.connector: Optional[aiohttp.BaseConnector] = connector

        # Validate the retry parameters.
        if (
            not isinstance(max_retries, int)
            or isinstance(max_retries, bool)
            or max_retries < 0
        ):
            raise TypeError("max_retries must be a non-negative int")
        if (
            not isinstance(retry_delay, (int, float))
            or isinstance(retry_delay, bool)
            or not math.isfinite(retry_delay)
            or retry_delay < 0
        ):
            raise TypeError("retry_delay must be a non-negative number")
        self.max_retries: int = max_retries
        self.retry_delay: float = float(retry_delay)

        # Store current state of TTS.
        self.state: CommunicateState = {
            "partial_text": b"",
            "offset_compensation": 0,
            "last_duration_offset": 0,
            "stream_was_called": False,
            "chunk_audio_bytes": 0,
            "cumulative_audio_bytes": 0,
        }

    def __parse_metadata(self, data: bytes) -> TTSChunk:
        for meta_obj in json.loads(data)["Metadata"]:
            meta_type = meta_obj["Type"]
            if meta_type in ("WordBoundary", "SentenceBoundary"):
                current_offset = (
                    meta_obj["Data"]["Offset"] + self.state["offset_compensation"]
                )
                current_duration = meta_obj["Data"]["Duration"]
                return {
                    "type": meta_type,
                    "offset": current_offset,
                    "duration": current_duration,
                    "text": unescape(meta_obj["Data"]["text"]["Text"]),
                }
            if meta_type in ("SessionEnd",):
                continue
            raise UnknownResponse(f"Unknown metadata type: {meta_type}")
        raise UnexpectedResponse("No WordBoundary metadata found")

    def __compensate_offset(self) -> None:
        """Update inter-chunk offset_compensation from cumulative CBR audio bytes.

        The output format is audio-24khz-48kbitrate-mono-mp3 (48 kbps CBR).
        For any CBR stream the byte-to-tick conversion is exact integer
        arithmetic:  ticks = total_bytes * 8 * 10_000_000 // 48_000.

        This replaces the previous metadata-based accumulation which drifted
        on long texts due to variable AI silence and Microsoft's integer
        overflow in reported offsets.
        """
        self.state["cumulative_audio_bytes"] += self.state["chunk_audio_bytes"]
        self.state["offset_compensation"] = (
            self.state["cumulative_audio_bytes"]
            * 8
            * TICKS_PER_SECOND
            // MP3_BITRATE_BPS
        )
        self.state["chunk_audio_bytes"] = 0

    async def __stream(self) -> AsyncGenerator[TTSChunk, None]:
        async def send_command_request() -> None:
            """Sends the command request to the service."""
            word_boundary = self.tts_config.boundary == "WordBoundary"
            wd = "true" if word_boundary else "false"
            sq = "true" if not word_boundary else "false"
            await websocket.send_str(
                f"X-Timestamp:{date_to_string()}\r\n"
                "Content-Type:application/json; charset=utf-8\r\n"
                "Path:speech.config\r\n\r\n"
                '{"context":{"synthesis":{"audio":{"metadataoptions":{'
                f'"sentenceBoundaryEnabled":"{sq}","wordBoundaryEnabled":"{wd}"'
                "},"
                '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"'
                "}}}}\r\n"
            )

        async def send_ssml_request() -> None:
            """Sends the SSML request to the service."""
            await websocket.send_str(
                ssml_headers_plus_data(
                    connect_id(),
                    date_to_string(),
                    mkssml(
                        self.tts_config,
                        self.state["partial_text"],
                    ),
                )
            )

        # audio_was_received indicates whether we have received audio data
        # from the websocket. This is so we can raise an exception if we
        # don't receive any audio data.
        audio_was_received = False

        # turn_ended indicates whether the service finished the request.
        # If the connection closes before that, the response is incomplete.
        turn_ended = False

        # The paths of the text messages received, for error reporting.
        received_paths: list[str] = []

        # Create a new connection to the service.
        async with (
            aiohttp.ClientSession(
                connector=self.connector,
                # Every request opens its own session, and closing a session
                # that owns the caller's connector would break the next one.
                connector_owner=self.connector is None,
                trust_env=True,
                timeout=self.session_timeout,
            ) as session,
            session.ws_connect(
                f"{WSS_URL}&ConnectionId={connect_id()}"
                f"&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
                f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}",
                compress=15,
                proxy=self.proxy,
                headers=DRM.headers_with_muid(WSS_HEADERS),
                ssl=SSL_CTX,
                **ws_receive_timeout(self.receive_timeout),
            ) as websocket,
        ):
            await send_command_request()

            await send_ssml_request()

            async for received in websocket:
                if received.type == aiohttp.WSMsgType.TEXT:
                    try:
                        parameters, data = parse_text_message(
                            received.data.encode("utf-8")
                        )
                    except ValueError as err:
                        raise UnexpectedResponse(str(err)) from err

                    path = parameters.get(b"Path", None)
                    if path is not None:
                        received_paths.append(path.decode("utf-8", "replace"))
                    if path == b"audio.metadata":
                        # Parse the metadata and yield it.
                        parsed_metadata = self.__parse_metadata(data)
                        yield parsed_metadata

                        # Update the last duration offset for use by the next SSML request.
                        self.state["last_duration_offset"] = (
                            parsed_metadata["offset"] + parsed_metadata["duration"]
                        )
                    elif path == b"turn.end":
                        # Compute inter-chunk offset from actual CBR
                        # audio bytes (see __compensate_offset).
                        self.__compensate_offset()
                        turn_ended = True
                        break
                    elif path not in (b"response", b"turn.start"):
                        raise UnknownResponse("Unknown path received")
                elif received.type == aiohttp.WSMsgType.BINARY:
                    try:
                        parameters, data = parse_binary_message(received.data)
                    except ValueError as err:
                        raise UnexpectedResponse(str(err)) from err

                    # Check if the path is audio.
                    if parameters.get(b"Path") != b"audio":
                        raise UnexpectedResponse(
                            "Received binary message, but the path is not audio."
                        )

                    # At termination of the stream, the service sends a binary message
                    # with no Content-Type; this is expected. What is not expected is for
                    # an audio stream to be sent with no data.
                    content_type = parameters.get(b"Content-Type", None)
                    if content_type not in (b"audio/mpeg", None):
                        raise UnexpectedResponse(
                            "Received binary message, but with an unexpected Content-Type."
                        )

                    # We only allow no Content-Type if there is no data.
                    if content_type is None:
                        if len(data) == 0:
                            continue

                        # If the data is not empty, then we need to raise an exception.
                        raise UnexpectedResponse(
                            "Received binary message with no Content-Type, but with data."
                        )

                    # If the data is empty now, then we need to raise an exception.
                    if len(data) == 0:
                        raise UnexpectedResponse(
                            "Received binary message, but it is missing the audio data."
                        )

                    # Yield the audio data and count bytes for offset compensation.
                    audio_was_received = True
                    self.state["chunk_audio_bytes"] += len(data)
                    yield {"type": "audio", "data": data}
                elif received.type == aiohttp.WSMsgType.ERROR:
                    raise WebSocketError(
                        received.data if received.data else "Unknown error"
                    )

            check_response(
                tuple(received_paths),
                turn_ended=turn_ended,
                audio_was_received=audio_was_received,
                close_code=websocket.close_code,
            )

    async def stream(
        self,
    ) -> AsyncGenerator[TTSChunk, None]:
        """
        Streams audio and metadata from the service.

        Raises:
            NoAudioReceived: If no audio is received from the service, or
                the text is empty or contains only whitespace.
            ConnectionClosedBeforeAudio: If the service keeps closing the
                connection before sending audio after max_retries retries.
                It's a subclass of NoAudioReceived.
            IncompleteAudio: If the service closes the connection after
                sending part of the audio.
            UnexpectedResponse: If the response from the service is unexpected.
            UnknownResponse: If the response from the service is unknown.
            WebSocketError: If there is an error with the websocket.
        """

        # Check if stream was called before.
        if self.state["stream_was_called"]:
            raise RuntimeError("stream can only be called once.")
        self.state["stream_was_called"] = True

        # Stream the audio and metadata from the service.
        for self.state["partial_text"] in self.texts:  # noqa: B020
            drm_retried = False
            retries = 0
            while True:
                self.state["chunk_audio_bytes"] = 0
                yielded = False
                responses = self.__stream()
                try:
                    async for message in responses:
                        yielded = True
                        yield message
                    break
                except aiohttp.ClientResponseError as e:
                    if e.status != 403 or drm_retried:
                        raise
                    DRM.handle_client_response_error(e)
                    drm_retried = True
                except ConnectionClosedBeforeAudio:
                    # Nothing was yielded for this chunk, so it can be
                    # requested again without duplicating any output.
                    if yielded or retries >= self.max_retries:
                        raise
                    await asyncio.sleep(self.retry_delay * 2**retries)
                    retries += 1
                finally:
                    # If the caller stops early, close the connection now
                    # rather than whenever the inner generator is collected.
                    await responses.aclose()

        # Splitting drops blank text, so there was no chunk to request.
        if not self.state["partial_text"]:
            raise NoAudioReceived(
                "The text is empty or contains only whitespace, so there is nothing "
                f"to speak. See {TROUBLESHOOTING_URL}"
            )

    @contextmanager
    def __open_outputs(
        self,
        audio_fname: Union[str, bytes],
        metadata_fname: Optional[Union[str, bytes]],
    ) -> Iterator[Callable[[TTSChunk], None]]:
        """Open the output files and yield a function that writes one chunk."""
        metadata: Union[TextIOWrapper, AbstractContextManager[None]] = (
            open(metadata_fname, "w", encoding="utf-8")
            if metadata_fname is not None
            else nullcontext()
        )
        with metadata, open(audio_fname, "wb") as audio:

            def write(message: TTSChunk) -> None:
                if message["type"] == "audio":
                    audio.write(message["data"])
                elif isinstance(metadata, TextIOWrapper) and message["type"] in (
                    "WordBoundary",
                    "SentenceBoundary",
                ):
                    json.dump(message, metadata)
                    metadata.write("\n")

            yield write

    async def save(
        self,
        audio_fname: Union[str, bytes],
        metadata_fname: Optional[Union[str, bytes]] = None,
    ) -> None:
        """
        Save the audio and metadata to the specified files.
        """
        with self.__open_outputs(audio_fname, metadata_fname) as write:
            async for message in self.stream():
                write(message)

    def stream_sync(self) -> Generator[TTSChunk, None, None]:
        """Synchronous interface for async stream method"""

        async def get_items() -> None:
            async for item in self.stream():
                # Wait for room instead of queueing without bound: a slow
                # consumer (playing the audio back in real time, say) must
                # not let the producer synthesize the whole text into
                # memory ahead of it. The sleep keeps the wait cancellable
                # and lets the loop keep reading from the connection.
                while not consumer_done.is_set():
                    try:
                        queue.put_nowait(item)
                        break
                    except Full:
                        await asyncio.sleep(0.05)
                else:
                    return

        # Bounded, so the producer above can only run a few chunks ahead
        # of the consumer.
        queue: Queue[Union[TTSChunk, BaseException, None]] = Queue(maxsize=16)
        loop = asyncio.new_event_loop()
        task = loop.create_task(get_items())
        worker_done = threading.Event()
        consumer_done = threading.Event()

        def put_sentinel(item: Union[BaseException, None]) -> None:
            # The error and end-of-stream markers go through the same
            # bounded queue, so they have to wait for room like any chunk
            # -- but not forever: if the consumer has already stopped,
            # nobody will ever make room, and blocking here would hang
            # the executor shutdown in the consumer's cleanup.
            while not consumer_done.is_set():
                try:
                    queue.put(item, timeout=0.05)
                    return
                except Full:
                    continue

        def fetch_async_items() -> None:
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(task)
            except BaseException as exc:  # pylint: disable=broad-exception-caught
                # Hand the error to the consumer, otherwise it would wait forever.
                put_sentinel(exc)
            finally:
                try:
                    # Runs here rather than in the caller's thread, which may
                    # already have an event loop running.
                    loop.run_until_complete(loop.shutdown_asyncgens())
                finally:
                    asyncio.set_event_loop(None)
                    worker_done.set()
                    put_sentinel(None)

        try:
            with concurrent.futures.ThreadPoolExecutor() as executor:
                executor.submit(fetch_async_items)
                try:
                    while True:
                        item = queue.get()
                        if item is None:
                            break
                        if isinstance(item, BaseException):
                            raise item
                        yield item
                finally:
                    # If the consumer stopped early (break, an exception or
                    # Ctrl+C), cancel the remaining requests instead of
                    # waiting for the rest of the text to be synthesized.
                    # consumer_done also releases a producer or sentinel
                    # waiting for room in the bounded queue.
                    consumer_done.set()
                    loop.call_soon_threadsafe(task.cancel)
        finally:
            # A second Ctrl+C can interrupt the executor while the worker is
            # still running the loop. Closing it then would raise and hide the
            # KeyboardInterrupt, so leave it for the garbage collector.
            if worker_done.is_set():
                loop.close()

    def save_sync(
        self,
        audio_fname: Union[str, bytes],
        metadata_fname: Optional[Union[str, bytes]] = None,
    ) -> None:
        """Synchronous interface for async save method."""
        # Built on stream_sync() so that Ctrl+C cancels the remaining
        # requests instead of waiting for the whole text to be synthesized.
        with self.__open_outputs(audio_fname, metadata_fname) as write:
            for message in self.stream_sync():
                write(message)
