"""Generate subtitles from WordBoundary and SentenceBoundary events."""

from datetime import timedelta
from typing import Optional

from .constants import TICKS_PER_SECOND
from .srt import Subtitle, compose
from .typing import TTSChunk


def _ticks_to_timedelta(ticks: float) -> timedelta:
    """Convert the service's 100-nanosecond ticks to a timedelta."""
    return timedelta(microseconds=int(ticks) // (TICKS_PER_SECOND // 1_000_000))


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
        if msg["type"] not in ("WordBoundary", "SentenceBoundary"):
            raise ValueError(
                "Invalid message type, expected 'WordBoundary' or 'SentenceBoundary'."
            )

        if self.type is None:
            self.type = msg["type"]
        elif self.type != msg["type"]:
            raise ValueError(
                f"Expected message type '{self.type}', but got '{msg['type']}'."
            )

        self.cues.append(
            Subtitle(
                index=len(self.cues) + 1,
                start=_ticks_to_timedelta(msg["offset"]),
                end=_ticks_to_timedelta(msg["offset"] + msg["duration"]),
                content=msg["text"],
            )
        )

    def get_srt(self) -> str:
        """
        Get the SRT formatted subtitles from the SubMaker object.

        Returns:
            str: The SRT formatted subtitles.
        """
        return compose(self.cues)

    def __str__(self) -> str:
        return self.get_srt()
