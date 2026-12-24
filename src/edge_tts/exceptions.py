"""Custom exceptions for the edge-tts package."""

from typing import Optional


class EdgeTTSException(Exception):
    """Base exception for the edge-tts package."""


class UnknownResponse(EdgeTTSException):
    """Raised when an unknown response is received from the server."""


class UnexpectedResponse(EdgeTTSException):
    """Raised when an unexpected response is received from the server.

    This hasn't happened yet, but it's possible that the server will
    change its response format in the future."""


class NoAudioReceived(EdgeTTSException):
    """Raised when no audio is received from the server.

    Attributes:
        close_code: The WebSocket close code if the server closed the
            connection before finishing the request, otherwise None.
        received: The paths of the text messages received before the
            failure, in order (for example ``("response", "turn.start")``).
    """

    def __init__(
        self,
        message: str,
        *,
        close_code: Optional[int] = None,
        received: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.close_code = close_code
        self.received = received


class ConnectionClosedBeforeAudio(NoAudioReceived):
    """Raised when the server closes the connection before sending any audio.

    This is usually a temporary problem on the service side (an overloaded
    voice) or rate limiting or blocking of the client's IP address, not a
    problem with the request. Communicate retries it automatically."""


class IncompleteAudio(EdgeTTSException):
    """Raised when the server closes the connection after some audio was
    sent but before the request was finished, so the audio is truncated.

    Attributes:
        close_code: The WebSocket close code, if any.
        received: The paths of the text messages received before the
            connection was closed, in order.
    """

    def __init__(
        self,
        message: str,
        *,
        close_code: Optional[int] = None,
        received: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.close_code = close_code
        self.received = received


class UnknownVoice(EdgeTTSException):
    """Raised when a voice is not in the service's voice list.

    Attributes:
        voice: The requested voice as a short name.
        suggestions: Short names of voices with similar names, if any.
    """

    def __init__(
        self,
        message: str,
        *,
        voice: str = "",
        suggestions: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.voice = voice
        self.suggestions = suggestions


class WebSocketError(EdgeTTSException):
    """Raised when a WebSocket error occurs."""


class SkewAdjustmentError(EdgeTTSException):
    """Raised when an error occurs while adjusting the clock skew."""
