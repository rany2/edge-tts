"""Tests for the pure helpers and offline behaviour of edge_tts.communicate."""

import locale
import time
from unittest import mock
from xml.sax.saxutils import escape

import pytest

from edge_tts.communicate import Communicate
from edge_tts.config import TTSConfig
from edge_tts.protocol import (
    date_to_string,
    get_headers_and_data,
    mkssml,
    ssml_headers_plus_data,
)
from edge_tts.text import remove_incompatible_characters, split_text_by_byte_length


class TestGetHeadersAndData:
    def test_parses_headers_and_body(self) -> None:
        message = b"Path:audio\r\nX-RequestId:abc\r\n\r\nBODY"
        header_length = message.find(b"\r\n\r\n")
        headers, data = get_headers_and_data(message, header_length)
        assert headers == {b"Path": b"audio", b"X-RequestId": b"abc"}
        # Only the first CRLF of the separator is skipped; JSON parsing of
        # text frames tolerates the leftover whitespace.
        assert data == b"\r\nBODY"

    def test_value_may_contain_colon(self) -> None:
        message = b"X-Timestamp:12:34:56\r\n\r\n"
        headers, _ = get_headers_and_data(message, message.find(b"\r\n\r\n"))
        assert headers == {b"X-Timestamp": b"12:34:56"}

    def test_rejects_str(self) -> None:
        with pytest.raises(TypeError):
            get_headers_and_data("Path:audio", 10)  # type: ignore[arg-type]


class TestRemoveIncompatibleCharacters:
    def test_replaces_control_characters_with_space(self) -> None:
        assert remove_incompatible_characters("a\vb\x00c\x1fd") == "a b c d"

    def test_keeps_tab_newline_and_carriage_return(self) -> None:
        assert remove_incompatible_characters("a\tb\nc\rd") == "a\tb\nc\rd"

    def test_accepts_bytes(self) -> None:
        assert remove_incompatible_characters("é\v".encode()) == "é "

    def test_rejects_other_types(self) -> None:
        with pytest.raises(TypeError):
            remove_incompatible_characters(1)  # type: ignore[arg-type]


class TestSplitTextByByteLength:
    def test_short_text_is_single_chunk(self) -> None:
        assert list(split_text_by_byte_length("hello world", 100)) == [b"hello world"]

    def test_prefers_newline_over_space(self) -> None:
        chunks = list(split_text_by_byte_length("aa bb\ncc dd", 8))
        assert chunks == [b"aa bb", b"cc dd"]

    def test_splits_on_space(self) -> None:
        chunks = list(split_text_by_byte_length("one two three four", 9))
        assert chunks == [b"one two", b"three", b"four"]

    def test_chunks_are_stripped_and_empty_dropped(self) -> None:
        chunks = list(split_text_by_byte_length("   a   b   ", 3))
        assert chunks == [b"a", b"b"]

    def test_hard_split_without_whitespace(self) -> None:
        # Regression test for #506.
        chunks = list(split_text_by_byte_length("abcdefghij", 4))
        assert chunks == [b"abcd", b"efgh", b"ij"]

    def test_never_splits_multibyte_character(self) -> None:
        text = "ééééé"  # 2 bytes each
        chunks = list(split_text_by_byte_length(text, 3))
        assert all(len(c) <= 3 for c in chunks)
        assert "".join(c.decode("utf-8") for c in chunks) == text

    def test_never_splits_xml_entity(self) -> None:
        text = escape("aaaa&bbbb")  # aaaa&amp;bbbb
        chunks = list(split_text_by_byte_length(text, 6))
        assert chunks == [b"aaaa", b"&amp;b", b"bbb"]

    @pytest.mark.parametrize(
        "text",
        ["word " * 500, "x" * 3000, "日本語" * 400, escape("a&b<c>d " * 300)],
        ids=["words", "no-whitespace", "multibyte", "entities"],
    )
    def test_chunks_respect_limit_and_preserve_content(self, text: str) -> None:
        limit = 100
        chunks = list(split_text_by_byte_length(text, limit))
        assert all(0 < len(c) <= limit for c in chunks)
        # Splitting may only drop whitespace, never content.
        assert b"".join(b"".join(chunks).split()) == b"".join(text.encode().split())

    def test_mixed_boundaries_across_successive_windows(self) -> None:
        text = "intro x\n完結&amp;🦊\nnext &lt;end"
        assert list(split_text_by_byte_length(text, 9)) == [
            b"intro x",
            "完結".encode(),
            "&amp;🦊".encode(),
            b"next",
            b"&lt;end",
        ]

    def test_entity_larger_than_limit_raises(self) -> None:
        with pytest.raises(ValueError):
            list(split_text_by_byte_length("&amp;&amp;", 3))

    def test_accepts_bytes(self) -> None:
        assert list(split_text_by_byte_length(b"a b", 1)) == [b"a", b"b"]

    def test_rejects_non_positive_length(self) -> None:
        with pytest.raises(ValueError):
            list(split_text_by_byte_length("abc", 0))

    def test_rejects_other_types(self) -> None:
        with pytest.raises(TypeError):
            list(split_text_by_byte_length(1, 10))  # type: ignore[arg-type]


class TestSsml:
    def test_mkssml(self) -> None:
        tc = TTSConfig("en-US-GuyNeural", "+5%", "-10%", "+2Hz", "WordBoundary")
        assert mkssml(tc, b"hi &amp; bye") == (
            "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
            "xml:lang='en-US'>"
            "<voice name='Microsoft Server Speech Text to Speech Voice "
            "(en-US, GuyNeural)'>"
            "<prosody pitch='+2Hz' rate='+5%' volume='-10%'>hi &amp; bye</prosody>"
            "</voice></speak>"
        )

    def test_ssml_headers_plus_data(self) -> None:
        assert ssml_headers_plus_data("rid", "ts", "<speak/>") == (
            "X-RequestId:rid\r\n"
            "Content-Type:application/ssml+xml\r\n"
            "X-Timestamp:tsZ\r\n"
            "Path:ssml\r\n\r\n<speak/>"
        )


class TestDateToString:
    @pytest.mark.parametrize(
        "ts, expected",
        [
            (
                time.struct_time((2026, 1, 5, 1, 2, 3, 0, 5, 0)),
                "Mon Jan 05 2026 01:02:03 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 2, 3, 4, 5, 6, 1, 34, 0)),
                "Tue Feb 03 2026 04:05:06 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 3, 4, 7, 8, 9, 2, 63, 0)),
                "Wed Mar 04 2026 07:08:09 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 4, 2, 10, 11, 12, 3, 92, 0)),
                "Thu Apr 02 2026 10:11:12 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 5, 1, 13, 14, 15, 4, 121, 0)),
                "Fri May 01 2026 13:14:15 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 6, 6, 16, 17, 18, 5, 157, 0)),
                "Sat Jun 06 2026 16:17:18 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 7, 5, 19, 20, 21, 6, 186, 0)),
                "Sun Jul 05 2026 19:20:21 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 8, 10, 0, 0, 0, 0, 222, 0)),
                "Mon Aug 10 2026 00:00:00 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 9, 15, 23, 59, 59, 1, 258, 0)),
                "Tue Sep 15 2026 23:59:59 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 10, 21, 12, 30, 45, 2, 294, 0)),
                "Wed Oct 21 2026 12:30:45 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 11, 19, 8, 9, 10, 3, 323, 0)),
                "Thu Nov 19 2026 08:09:10 GMT+0000 (Coordinated Universal Time)",
            ),
            (
                time.struct_time((2026, 12, 6, 1, 2, 3, 6, 340, 0)),
                "Sun Dec 06 2026 01:02:03 GMT+0000 (Coordinated Universal Time)",
            ),
        ],
    )
    def test_formats_english_utc_string(
        self, ts: time.struct_time, expected: str
    ) -> None:
        with mock.patch("edge_tts.protocol.time.gmtime", return_value=ts):
            assert date_to_string() == expected

    def test_independent_of_lc_time_locale(self) -> None:
        sample = time.struct_time((2026, 12, 6, 1, 2, 3, 6, 340, 0))
        prev_locale = locale.setlocale(locale.LC_TIME)
        try:
            switched = False
            for candidate in (
                "fr_FR.UTF-8",
                "fr_FR",
                "de_DE.UTF-8",
                "de_DE",
                "es_ES.UTF-8",
                "es_ES",
            ):
                try:
                    locale.setlocale(locale.LC_TIME, candidate)
                except locale.Error:
                    continue
                if time.strftime("%a %b", sample) != "Sun Dec":
                    switched = True
                    break
            if not switched:
                pytest.skip("no non-English LC_TIME locale installed")

            with mock.patch("edge_tts.protocol.time.gmtime", return_value=sample):
                assert (
                    date_to_string()
                    == "Sun Dec 06 2026 01:02:03 GMT+0000 (Coordinated Universal Time)"
                )
        finally:
            locale.setlocale(locale.LC_TIME, prev_locale)


class TestCommunicateInit:
    def test_text_is_cleaned_and_escaped(self) -> None:
        assert list(Communicate("a < b\v& c").texts) == [b"a &lt; b &amp; c"]

    @pytest.mark.parametrize(
        "kwargs, exc",
        [
            ({"text": 1}, TypeError),
            ({"text": "x", "proxy": 1}, TypeError),
            ({"text": "x", "connect_timeout": "1"}, TypeError),
            ({"text": "x", "receive_timeout": None}, TypeError),
            ({"text": "x", "connect_timeout": True}, TypeError),
            ({"text": "x", "connect_timeout": 0}, TypeError),
            ({"text": "x", "receive_timeout": -1}, TypeError),
            ({"text": "x", "connector": object()}, TypeError),
            ({"text": "x", "max_retries": -1}, TypeError),
            ({"text": "x", "max_retries": 1.5}, TypeError),
            ({"text": "x", "max_retries": True}, TypeError),
            ({"text": "x", "retry_delay": -1}, TypeError),
            ({"text": "x", "retry_delay": "1"}, TypeError),
            ({"text": "x", "rate": "fast"}, ValueError),
            ({"text": "x", "boundary": "word"}, ValueError),
            ({"text": "x", "boundary": 1}, TypeError),
        ],
    )
    def test_invalid_arguments(
        self, kwargs: dict[str, object], exc: type[Exception]
    ) -> None:
        with pytest.raises(exc):
            Communicate(**kwargs)  # type: ignore[arg-type]
