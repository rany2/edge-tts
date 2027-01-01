"""Building and parsing the messages exchanged with the TTS WebSocket service."""

import time
import uuid
from typing import Union

from .config import TTSConfig


def _parse_headers(header_bytes: bytes) -> dict[bytes, bytes]:
    headers: dict[bytes, bytes] = {}
    for line in header_bytes.split(b"\r\n"):
        if not line:
            continue
        key, sep, value = line.partition(b":")
        if not sep:
            raise ValueError(f"Malformed header line: {line!r}")
        headers[key] = value
    return headers


def get_headers_and_data(
    data: bytes, header_length: int
) -> tuple[dict[bytes, bytes], bytes]:
    """
    Returns the headers and data from the given data.

    Args:
        data (bytes): The data to be parsed.
        header_length (int): The length of the header.

    Returns:
        tuple: The headers and data to be used in the request.
    """
    if not isinstance(data, bytes):
        raise TypeError("data must be bytes")
    if header_length < 0 or header_length > len(data):
        raise ValueError("header_length is out of range")
    if data[header_length : header_length + 2] != b"\r\n":
        # Without this check a truncated frame, or a header_length that
        # does not point at the separator, silently loses the bytes the
        # slice below skips instead of reporting a malformed message,
        # unlike parse_text_message() and parse_binary_message().
        raise ValueError("header_length does not point at the header separator")

    return _parse_headers(data[:header_length]), data[header_length + 2 :]


def parse_text_message(data: bytes) -> tuple[dict[bytes, bytes], bytes]:
    """Parse a CRLF-delimited text WebSocket frame into headers and body."""
    if not isinstance(data, bytes):
        raise TypeError("data must be bytes")

    header_length = data.find(b"\r\n\r\n")
    if header_length < 0:
        raise ValueError("Received text message without a header separator.")

    return _parse_headers(data[:header_length]), data[header_length + 4 :]


def parse_binary_message(data: bytes) -> tuple[dict[bytes, bytes], bytes]:
    """Parse a length-prefixed binary WebSocket frame into headers and payload."""
    if not isinstance(data, bytes):
        raise TypeError("data must be bytes")
    if len(data) < 2:
        raise ValueError(
            "We received a binary message, but it is missing the header length."
        )

    header_length = int.from_bytes(data[:2], "big")
    if header_length + 2 > len(data):
        raise ValueError("The header length is greater than the length of the data.")

    return _parse_headers(data[2 : 2 + header_length]), data[2 + header_length :]


def connect_id() -> str:
    """
    Returns a UUID without dashes.

    Returns:
        str: A UUID without dashes.
    """
    return uuid.uuid4().hex


def mkssml(tc: TTSConfig, escaped_text: Union[str, bytes]) -> str:
    """
    Creates a SSML string from the given parameters.

    Args:
        tc (TTSConfig): The TTS configuration.
        escaped_text (str or bytes): The escaped text. If bytes, it must be UTF-8 encoded.

    Returns:
        str: The SSML string.
    """
    if isinstance(escaped_text, bytes):
        escaped_text = escaped_text.decode("utf-8")

    return (
        "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
        f"<voice name='{tc.voice}'>"
        f"<prosody pitch='{tc.pitch}' rate='{tc.rate}' volume='{tc.volume}'>"
        f"{escaped_text}"
        "</prosody>"
        "</voice>"
        "</speak>"
    )


# Fixed English names: time.strftime's %a and %b follow LC_TIME, but the
# X-Timestamp header must stay in the exact ASCII format Edge expects.
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def date_to_string() -> str:
    """
    Return Javascript-style date string.

    Returns:
        str: Javascript-style date string.
    """
    # Always UTC; the trailing zone label is fixed text rather than %Z, which
    # would give an abbreviation (EEST) instead of the full zone name.
    now = time.gmtime()
    return (
        f"{_DAYS[now.tm_wday]} {_MONTHS[now.tm_mon - 1]} "
        f"{now.tm_mday:02d} {now.tm_year:04d} "
        f"{now.tm_hour:02d}:{now.tm_min:02d}:{now.tm_sec:02d} "
        "GMT+0000 (Coordinated Universal Time)"
    )


def ssml_headers_plus_data(request_id: str, timestamp: str, ssml: str) -> str:
    """
    Returns the headers and data to be used in the request.

    Returns:
        str: The headers and data to be used in the request.
    """

    return (
        f"X-RequestId:{request_id}\r\n"
        "Content-Type:application/ssml+xml\r\n"
        f"X-Timestamp:{timestamp}Z\r\n"  # This is not a mistake, Microsoft Edge bug.
        "Path:ssml\r\n\r\n"
        f"{ssml}"
    )
