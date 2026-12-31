"""Generate subtitles from WordBoundary and SentenceBoundary events."""

import math
from datetime import timedelta
from typing import Optional

from .constants import TICKS_PER_SECOND
from .srt import Subtitle, compose
from .typing import TTSChunk


def _ticks_to_timedelta(ticks: float) -> timedelta:
    """Convert the service's 100-nanosecond ticks to a timedelta."""
    return timedelta(microseconds=ticks * 1_000_000 / TICKS_PER_SECOND)


def _boundary_fields(msg: TTSChunk) -> tuple[float, float, str]:
    """Return the validated (offset, duration, text) of a boundary message."""
    offset = msg.get("offset")
    duration = msg.get("duration")
    text = msg.get("text")

    if isinstance(offset, bool) or not isinstance(offset, (int, float)):
        raise ValueError("Invalid boundary message: 'offset' must be a finite number.")
    try:
        offset_is_finite = math.isfinite(offset)
    except OverflowError:
        # An int too large to convert to float is not a usable offset.
        offset_is_finite = False
    if not offset_is_finite:
        raise ValueError("Invalid boundary message: 'offset' must be a finite number.")

    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise ValueError(
            "Invalid boundary message: 'duration' must be a finite number."
        )
    try:
        duration_is_finite = math.isfinite(duration)
    except OverflowError:
        duration_is_finite = False
    if not duration_is_finite:
        raise ValueError(
            "Invalid boundary message: 'duration' must be a finite number."
        )

    if not isinstance(text, str):
        raise ValueError("Invalid boundary message: 'text' must be str.")

    return float(offset), float(duration), text


class SubMaker:
    """
    SubMaker is used to generate subtitles from WordBoundary and SentenceBoundary messages.
    """

    def __init__(self) -> None:
        self.cues: list[Subtitle] = []
        self.type: Optional[str] = None

    def feed(self, msg: TTSChunk) -> None:
        """
        Feed a WordBoundary or SentenceBoundary message to the SubMaker object.

        Args:
            msg (dict): The WordBoundary or SentenceBoundary message.

        Returns:
            None
        """
        if not isinstance(msg, dict):
            raise TypeError("msg must be dict")

        msg_type = msg.get("type")
        if msg_type not in ("WordBoundary", "SentenceBoundary"):
            raise ValueError(
                "Invalid message type, expected 'WordBoundary' or 'SentenceBoundary'."
            )

        if self.type is not None and self.type != msg_type:
            raise ValueError(
                f"Expected message type '{self.type}', but got '{msg_type}'."
            )

        offset, duration, text = _boundary_fields(msg)
        try:
            cue = Subtitle(
                index=len(self.cues) + 1,
                start=_ticks_to_timedelta(offset),
                end=_ticks_to_timedelta(offset + duration),
                content=text,
            )
        except OverflowError as err:
            raise ValueError(
                "Invalid boundary message: 'offset' and 'duration' are too large."
            ) from err

        # Only lock in the boundary type once the message has been accepted,
        # so a rejected message does not leave the maker unusable for the
        # other boundary type.
        self.type = msg_type
        self.cues.append(cue)

    def get_srt(self) -> str:
        """
        Get the SRT formatted subtitles from the SubMaker object.

        Returns:
            str: The SRT formatted subtitles.
        """
        return compose(self.cues)

    def __str__(self) -> str:
        return self.get_srt()
