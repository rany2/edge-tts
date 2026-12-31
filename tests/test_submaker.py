"""Tests for edge_tts.submaker."""

import math
from typing import cast

import pytest

from edge_tts.constants import TICKS_PER_SECOND
from edge_tts.submaker import SubMaker
from edge_tts.typing import TTSChunk


def _chunk(kind: str, start_s: float, dur_s: float, text: str) -> TTSChunk:
    return {
        "type": kind,  # type: ignore[typeddict-item]
        "offset": start_s * TICKS_PER_SECOND,
        "duration": dur_s * TICKS_PER_SECOND,
        "text": text,
    }


def test_generates_srt_from_boundaries() -> None:
    maker = SubMaker()
    maker.feed(_chunk("WordBoundary", 0.1, 0.5, "Hello"))
    maker.feed(_chunk("WordBoundary", 0.7, 0.25, "world"))
    assert maker.get_srt() == (
        "1\n00:00:00,100 --> 00:00:00,600\nHello\n\n"
        "2\n00:00:00,700 --> 00:00:00,950\nworld\n\n"
    )
    assert str(maker) == maker.get_srt()


def test_empty() -> None:
    assert SubMaker().get_srt() == ""


def test_rejects_non_boundary_messages() -> None:
    with pytest.raises(ValueError, match="Invalid message type"):
        SubMaker().feed({"type": "audio", "data": b""})


def test_rejects_mixed_boundary_types() -> None:
    maker = SubMaker()
    maker.feed(_chunk("SentenceBoundary", 0, 1, "a"))
    with pytest.raises(ValueError, match="Expected message type"):
        maker.feed(_chunk("WordBoundary", 1, 1, "b"))


@pytest.mark.parametrize(
    "msg",
    [
        cast(TTSChunk, {"type": "WordBoundary"}),
        cast(TTSChunk, {"type": "WordBoundary", "offset": 0, "duration": 1}),
        cast(
            TTSChunk,
            {"type": "WordBoundary", "offset": "0", "duration": 1, "text": "a"},
        ),
        cast(
            TTSChunk,
            {"type": "WordBoundary", "offset": True, "duration": 1, "text": "a"},
        ),
        cast(
            TTSChunk,
            {"type": "WordBoundary", "offset": math.nan, "duration": 1, "text": "a"},
        ),
        cast(
            TTSChunk,
            {"type": "WordBoundary", "offset": 0, "duration": math.inf, "text": "a"},
        ),
        cast(
            TTSChunk,
            {"type": "WordBoundary", "offset": 10**400, "duration": 1, "text": "a"},
        ),
        cast(
            TTSChunk,
            {"type": "WordBoundary", "offset": 0, "duration": 1, "text": None},
        ),
        cast(
            TTSChunk,
            {"type": "WordBoundary", "offset": 0, "duration": 1, "text": 123},
        ),
    ],
    ids=[
        "missing-fields",
        "missing-text",
        "offset-not-a-number",
        "offset-bool",
        "offset-nan",
        "duration-infinite",
        "offset-too-large",
        "text-none",
        "text-not-str",
    ],
)
def test_rejects_malformed_boundary_messages(msg: TTSChunk) -> None:
    maker = SubMaker()
    with pytest.raises(ValueError, match="Invalid boundary message"):
        maker.feed(msg)
    assert maker.cues == []
    assert maker.type is None


def test_failed_feed_does_not_lock_boundary_type() -> None:
    maker = SubMaker()
    with pytest.raises(ValueError, match="Invalid boundary message"):
        maker.feed({"type": "WordBoundary"})
    # The rejected WordBoundary message added no cue, so the maker must
    # still accept SentenceBoundary messages.
    maker.feed(_chunk("SentenceBoundary", 0, 1, "a"))
    assert maker.get_srt() == "1\n00:00:00,000 --> 00:00:01,000\na\n\n"


def test_rejects_non_dict_message() -> None:
    with pytest.raises(TypeError, match="msg must be dict"):
        SubMaker().feed("WordBoundary")  # type: ignore[arg-type]


def test_zero_duration_cue_is_still_dropped_not_rejected() -> None:
    maker = SubMaker()
    maker.feed(_chunk("WordBoundary", 0, 0, "a"))
    maker.feed(_chunk("WordBoundary", 1, 1, "b"))
    assert maker.get_srt() == "1\n00:00:01,000 --> 00:00:02,000\nb\n\n"
