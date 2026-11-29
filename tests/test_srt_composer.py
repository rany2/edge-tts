"""Tests for edge_tts.srt_composer."""

from datetime import timedelta

import pytest

from edge_tts.srt_composer import (
    Subtitle,
    compose,
    make_legal_content,
    sort_and_reindex,
    timedelta_to_srt_timestamp,
)


def _sub(index: int, start: float, end: float, content: str = "x") -> Subtitle:
    return Subtitle(index, timedelta(seconds=start), timedelta(seconds=end), content)


class TestMakeLegalContent:
    @pytest.mark.parametrize(
        "content, expected",
        [
            ("foo", "foo"),
            ("foo\nbar", "foo\nbar"),
            ("\nfoo\n\nbar\n", "foo\nbar"),
            ("foo\n", "foo"),  # Regression test for #521.
            ("\n\n\nfoo", "foo"),
        ],
    )
    def test_cases(self, content: str, expected: str) -> None:
        assert make_legal_content(content) == expected


class TestTimedeltaToSrtTimestamp:
    @pytest.mark.parametrize(
        "delta, expected",
        [
            (timedelta(0), "00:00:00,000"),
            (timedelta(hours=1, minutes=23, seconds=4), "01:23:04,000"),
            (timedelta(milliseconds=1500), "00:00:01,500"),
            (timedelta(microseconds=999), "00:00:00,000"),
            (timedelta(days=1, hours=2), "26:00:00,000"),
        ],
    )
    def test_cases(self, delta: timedelta, expected: str) -> None:
        assert timedelta_to_srt_timestamp(delta) == expected


class TestSubtitle:
    def test_ordering_by_start_then_end(self) -> None:
        assert _sub(9, 1, 2) < _sub(1, 2, 3)
        assert _sub(1, 1, 2) < _sub(1, 1, 3)

    def test_equality_and_hash(self) -> None:
        assert _sub(1, 1, 2) == _sub(1, 1, 2)
        assert hash(_sub(1, 1, 2)) == hash(_sub(1, 1, 2))
        assert _sub(1, 1, 2) != _sub(2, 1, 2)

    def test_to_srt_custom_eol(self) -> None:
        assert _sub(1, 0, 1, "a\nb").to_srt(eol="\r\n") == (
            "1\r\n00:00:00,000 --> 00:00:01,000\r\na\r\nb\r\n\r\n"
        )

    def test_to_srt_without_index_uses_zero(self) -> None:
        sub = Subtitle(None, timedelta(0), timedelta(seconds=1), "x")
        assert sub.to_srt().startswith("0\n")


class TestSortAndReindex:
    def test_sorts_and_reindexes(self) -> None:
        subs = list(sort_and_reindex([_sub(5, 2, 3, "b"), _sub(7, 1, 2, "a")]))
        assert [(s.index, s.content) for s in subs] == [(1, "a"), (2, "b")]

    def test_start_index(self) -> None:
        subs = list(sort_and_reindex([_sub(0, 1, 2)], start_index=10))
        assert subs[0].index == 10

    @pytest.mark.parametrize(
        "bad",
        [_sub(0, 1, 2, "  "), _sub(0, -1, 2), _sub(0, 2, 2), _sub(0, 3, 2)],
        ids=["blank", "negative-start", "zero-length", "end-before-start"],
    )
    def test_skips_useless_subtitles(self, bad: Subtitle) -> None:
        subs = list(sort_and_reindex([bad, _sub(0, 5, 6, "ok")]))
        assert [(s.index, s.content) for s in subs] == [(1, "ok")]

    def test_no_skip(self) -> None:
        assert len(list(sort_and_reindex([_sub(0, 1, 2, "")], skip=False))) == 1

    def test_does_not_mutate_input_by_default(self) -> None:
        original = _sub(42, 1, 2)
        list(sort_and_reindex([original]))
        assert original.index == 42

    def test_in_place_mutates_input(self) -> None:
        original = _sub(42, 1, 2)
        list(sort_and_reindex([original], in_place=True))
        assert original.index == 1


class TestCompose:
    def test_single_subtitle(self) -> None:
        assert compose([_sub(1, 0, 1, "foo")]) == (
            "1\n00:00:00,000 --> 00:00:01,000\nfoo\n\n"
        )

    def test_trailing_newline_does_not_emit_blank_line(self) -> None:
        # Regression test for #521.
        assert compose([_sub(1, 0, 1, "foo\n")]) == (
            "1\n00:00:00,000 --> 00:00:01,000\nfoo\n\n"
        )

    def test_reindexes_by_default(self) -> None:
        srt = compose([_sub(9, 2, 3, "b"), _sub(8, 1, 2, "a")])
        assert srt.startswith("1\n00:00:01,000")
        assert "\n\n2\n00:00:02,000" in srt

    def test_without_reindex_keeps_order_and_indices(self) -> None:
        srt = compose([_sub(9, 2, 3, "b"), _sub(8, 1, 2, "a")], reindex=False)
        assert srt.startswith("9\n00:00:02,000")

    def test_empty(self) -> None:
        assert compose([]) == ""
