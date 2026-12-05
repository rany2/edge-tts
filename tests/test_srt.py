"""Tests for edge_tts.srt."""

from datetime import timedelta

import pytest

from edge_tts.srt import Subtitle, clean_content, compose, format_timestamp


def _sub(index: int, start: float, end: float, content: str = "x") -> Subtitle:
    return Subtitle(index, timedelta(seconds=start), timedelta(seconds=end), content)


class TestCleanContent:
    @pytest.mark.parametrize(
        "content, expected",
        [
            ("foo", "foo"),
            ("foo\nbar", "foo\nbar"),
            ("\nfoo\n\nbar\n", "foo\nbar"),
            ("foo\n", "foo"),  # Regression test for #521.
            ("\n\n\nfoo", "foo"),
            ("foo\r\n", "foo"),
            ("foo\r\n\r\nbar", "foo\nbar"),
            ("\r\nfoo\r\n\r\nbar\r\n", "foo\nbar"),
            ("foo\r\rbar", "foo\nbar"),
            ("foo\n   \nbar", "foo\nbar"),
            ("  foo\n  bar", "  foo\n  bar"),
        ],
    )
    def test_cases(self, content: str, expected: str) -> None:
        assert clean_content(content) == expected


class TestFormatTimestamp:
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
        assert format_timestamp(delta) == expected


class TestSubtitle:
    def test_equality_and_hash(self) -> None:
        assert _sub(1, 1, 2) == _sub(1, 1, 2)
        assert hash(_sub(1, 1, 2)) == hash(_sub(1, 1, 2))
        assert _sub(1, 1, 2) != _sub(2, 1, 2)

    def test_to_srt(self) -> None:
        assert _sub(3, 0, 1, "a\nb").to_srt() == (
            "3\n00:00:00,000 --> 00:00:01,000\na\nb\n\n"
        )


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

    def test_crlf_and_whitespace_blank_lines_do_not_split_cue(self) -> None:
        assert compose([_sub(1, 0, 1, "\r\nfoo\r\n\r\nbar\n   \nbaz\r\n")]) == (
            "1\n00:00:00,000 --> 00:00:01,000\nfoo\nbar\nbaz\n\n"
        )

    def test_sorts_and_reindexes(self) -> None:
        srt = compose([_sub(9, 2, 3, "b"), _sub(8, 1, 2, "a")])
        assert srt == (
            "1\n00:00:01,000 --> 00:00:02,000\na\n\n"
            "2\n00:00:02,000 --> 00:00:03,000\nb\n\n"
        )

    def test_ties_sort_by_end(self) -> None:
        srt = compose([_sub(1, 1, 3, "long"), _sub(2, 1, 2, "short")])
        assert srt.index("short") < srt.index("long")

    @pytest.mark.parametrize(
        "bad",
        [_sub(0, 1, 2, "  "), _sub(0, -1, 2), _sub(0, 2, 2), _sub(0, 3, 2)],
        ids=["blank", "negative-start", "zero-length", "end-before-start"],
    )
    def test_skips_useless_subtitles(self, bad: Subtitle) -> None:
        assert compose([bad, _sub(7, 5, 6, "ok")]) == (
            "1\n00:00:05,000 --> 00:00:06,000\nok\n\n"
        )

    def test_does_not_mutate_input(self) -> None:
        original = _sub(42, 1, 2)
        compose([original])
        assert original.index == 42

    def test_empty(self) -> None:
        assert compose([]) == ""
