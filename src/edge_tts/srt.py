"""Minimal SRT subtitle writer.

Derived from https://github.com/cdown/srt, trimmed down to the composing
functionality edge-tts needs (see https://github.com/rany2/edge-tts/issues/383).

Copyright (c) 2014-2023 Christopher Down
Copyright (c) 2025- rany <rany@riseup.net>

This file is licensed under the MIT License (MIT).
See the LICENSE file for details.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import timedelta

_BLANK_LINES = re.compile(r"\n\n+")


@dataclass(frozen=True)
class Subtitle:
    """A single subtitle cue."""

    index: int
    start: timedelta
    end: timedelta
    content: str

    def to_srt(self) -> str:
        """Format this cue as an SRT block."""
        return (
            f"{self.index}\n"
            f"{format_timestamp(self.start)} --> {format_timestamp(self.end)}\n"
            f"{clean_content(self.content)}\n\n"
        )


def format_timestamp(delta: timedelta) -> str:
    """Format a timedelta as an SRT timestamp (HH:MM:SS,mmm)."""
    total_ms = delta // timedelta(milliseconds=1)
    secs, msecs = divmod(total_ms, 1000)
    mins, secs = divmod(secs, 60)
    hrs, mins = divmod(mins, 60)
    return f"{hrs:02}:{mins:02}:{secs:02},{msecs:03}"


def clean_content(content: str) -> str:
    """Strip leading/trailing blank lines and collapse blank lines inside,
    since a blank line ends an SRT block."""
    return _BLANK_LINES.sub(
        "\n", content.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    )


def _is_useful(sub: Subtitle) -> bool:
    return bool(sub.content.strip()) and timedelta(0) <= sub.start < sub.end


def compose(subtitles: Iterable[Subtitle]) -> str:
    """
    Build an SRT document from subtitles.

    Cues are sorted by start time, cues that are empty, start before zero or
    have no duration are dropped, and the rest are renumbered from 1.
    """
    ordered = sorted(subtitles, key=lambda sub: (sub.start, sub.end, sub.index))
    useful = (sub for sub in ordered if _is_useful(sub))
    return "".join(
        replace(sub, index=index).to_srt() for index, sub in enumerate(useful, 1)
    )
