"""Tests for edge_tts.submaker."""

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


def test_sub_millisecond_ticks_do_not_round_up() -> None:
    maker = SubMaker()
    maker.feed(
        {"type": "WordBoundary", "offset": 999_995, "duration": 10_000, "text": "x"}
    )
    assert maker.get_srt() == "1\n00:00:00,099 --> 00:00:00,100\nx\n\n"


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
