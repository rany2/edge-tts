"""Tests for the pure helpers and offline behaviour of edge_tts.communicate."""

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape

import pytest

from edge_tts.communicate import Communicate
from edge_tts.config import TTSConfig
from edge_tts.protocol import (
    date_to_string,
    get_headers_and_data,
    mkssml,
    parse_binary_message,
    parse_text_message,
    ssml_headers_plus_data,
)
from edge_tts.text import remove_incompatible_characters, split_text_by_byte_length
from edge_tts.typing import TTSChunk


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

    @pytest.mark.parametrize("header_length", [-1, 11, 100])
    def test_rejects_out_of_range_header_length(self, header_length: int) -> None:
        with pytest.raises(ValueError):
            get_headers_and_data(b"Path:audio", header_length)

    def test_rejects_malformed_header_line(self) -> None:
        with pytest.raises(ValueError):
            get_headers_and_data(b"NotAHeader\r\n\r\n", 10)


class TestParseMessages:
    def test_parse_text_message(self) -> None:
        headers, body = parse_text_message(b"Path:audio\r\nX-RequestId:abc\r\n\r\nBODY")
        assert headers == {b"Path": b"audio", b"X-RequestId": b"abc"}
        assert body == b"BODY"

    def test_parse_text_message_rejects_invalid_input(self) -> None:
        with pytest.raises(TypeError):
            parse_text_message("Path:audio\r\n\r\n")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            parse_text_message(b"Path:audio")
        with pytest.raises(ValueError):
            parse_text_message(b"NotAHeader\r\n\r\nBODY")

    @pytest.mark.parametrize(
        "raw_headers",
        [
            b"Path:audio\r\nX-RequestId:abc\r\n",
            b"Path:audio\r\nX-RequestId:abc",
        ],
    )
    def test_parse_binary_message(self, raw_headers: bytes) -> None:
        frame = len(raw_headers).to_bytes(2, "big") + raw_headers + b"MP3"
        headers, body = parse_binary_message(frame)
        assert headers == {b"Path": b"audio", b"X-RequestId": b"abc"}
        assert body == b"MP3"

    def test_parse_binary_message_zero_header_length(self) -> None:
        assert parse_binary_message(b"\x00\x00MP3") == ({}, b"MP3")

    @pytest.mark.parametrize(
        "frame",
        [
            b"",
            b"\x00",
            b"\x00\x05abc",
            b"\x00\x05abcd",
            len(b"NotAHeader").to_bytes(2, "big") + b"NotAHeader",
        ],
    )
    def test_parse_binary_message_rejects_malformed_frames(self, frame: bytes) -> None:
        with pytest.raises(ValueError):
            parse_binary_message(frame)

    def test_parse_binary_message_rejects_str(self) -> None:
        with pytest.raises(TypeError):
            parse_binary_message("abc")  # type: ignore[arg-type]


class TestRemoveIncompatibleCharacters:
    def test_replaces_control_characters_with_space(self) -> None:
        assert remove_incompatible_characters("a\vb\x00c\x1fd") == "a b c d"

    def test_keeps_tab_newline_and_carriage_return(self) -> None:
        assert remove_incompatible_characters("a\tb\nc\rd") == "a\tb\nc\rd"

    def test_cleans_c0_controls_without_changing_other_unicode(self) -> None:
        controls = "".join(chr(code) for code in range(32))
        allowed = "é 中文 🎵\x7f\x85"
        expected = " " * 9 + "\t\n  \r" + " " * 18
        assert remove_incompatible_characters(controls + allowed) == expected + allowed

    @pytest.mark.parametrize("char", ["\ud800", "\udfff", "\ufffe", "\uffff"])
    def test_replaces_other_characters_xml_does_not_allow(self, char: str) -> None:
        # Half of a cut-off emoji is a lone surrogate, and PDF text extraction
        # can give U+FFFE. The characters next to these ranges must stay.
        text = f"\ud7ff{char}\ue000\ufffd\U00010000"
        assert remove_incompatible_characters(text) == "\ud7ff \ue000\ufffd\U00010000"
        assert list(Communicate(f"a{char}b").texts) == [b"a b"]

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

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "今天，天气好。我们去公园",
                ["今天，天气好。", "我们去公园"],
                id="sentence",
            ),
            pytest.param(
                "今天天气，我们去公园", ["今天天气，", "我们去公园"], id="pause"
            ),
            pytest.param(
                "「面白い！」と彼は言った", ["「面白い！」", "と彼は言った"], id="quote"
            ),
            pytest.param(
                "你好。 我们去公园散步", ["你好。", "我们去公园散步"], id="space"
            ),
        ],
    )
    def test_splits_after_cjk_punctuation(self, text: str, expected: list[str]) -> None:
        chunks = list(split_text_by_byte_length(text, 24))
        assert [chunk.decode("utf-8") for chunk in chunks] == expected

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
    def test_formats_english_utc_string(self) -> None:
        sample = time.struct_time((2026, 12, 6, 1, 2, 3, 6, 340, 0))
        with mock.patch("edge_tts.protocol.time.gmtime", return_value=sample):
            assert date_to_string() == (
                "Sun Dec 06 2026 01:02:03 GMT+0000 (Coordinated Universal Time)"
            )

    def test_does_not_call_strftime(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom(*args: object, **kwargs: object) -> str:
            raise AssertionError("date_to_string must not call strftime")

        sample = time.struct_time((2026, 12, 6, 1, 2, 3, 6, 340, 0))
        monkeypatch.setattr(time, "strftime", boom)
        with mock.patch("edge_tts.protocol.time.gmtime", return_value=sample):
            assert date_to_string() == (
                "Sun Dec 06 2026 01:02:03 GMT+0000 (Coordinated Universal Time)"
            )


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
            ({"text": "x", "retry_delay": float("nan")}, TypeError),
            ({"text": "x", "retry_delay": float("inf")}, TypeError),
            ({"text": "x", "retry_delay": float("-inf")}, TypeError),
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


class TestSaveSameFile:
    """Audio and metadata written to one file through two handles corrupt
    each other, so save()/save_sync() must reject it before truncating."""

    @staticmethod
    def _chunks() -> list[TTSChunk]:
        return [
            {"type": "audio", "data": b"audio"},
            {"type": "SentenceBoundary", "offset": 0, "duration": 1, "text": "hi"},
        ]

    def test_save_sync_rejects_same_file(self, tmp_path: Path) -> None:
        output = tmp_path / "out.mp3"
        output.write_bytes(b"keep me")

        def stream_sync(_self: Communicate) -> Iterator[TTSChunk]:
            yield from self._chunks()

        with (
            mock.patch.object(Communicate, "stream_sync", stream_sync),
            pytest.raises(ValueError, match="same file"),
        ):
            # A bytes path and a str path can still name the same file.
            Communicate("hello").save_sync(
                str(output).encode(), str(tmp_path / "./out.mp3")
            )
        assert output.read_bytes() == b"keep me"

    def test_save_rejects_same_file(self, tmp_path: Path) -> None:
        output = tmp_path / "out.mp3"
        output.write_bytes(b"keep me")

        async def stream(_self: Communicate) -> AsyncIterator[TTSChunk]:
            for chunk in self._chunks():
                yield chunk

        with (
            mock.patch.object(Communicate, "stream", stream),
            pytest.raises(ValueError, match="same file"),
        ):
            asyncio.run(
                Communicate("hello").save(str(output), str(tmp_path / "./out.mp3"))
            )
        assert output.read_bytes() == b"keep me"

    def test_save_sync_rejects_symlink_to_audio_file(self, tmp_path: Path) -> None:
        output = tmp_path / "out.mp3"
        output.write_bytes(b"keep me")
        link = tmp_path / "metadata.jsonl"
        try:
            link.symlink_to(output)
        except OSError:
            pytest.skip("symlinks are not available")

        def stream_sync(_self: Communicate) -> Iterator[TTSChunk]:
            yield from self._chunks()

        with (
            mock.patch.object(Communicate, "stream_sync", stream_sync),
            pytest.raises(ValueError, match="same file"),
        ):
            Communicate("hello").save_sync(str(output), str(link))
        assert output.read_bytes() == b"keep me"
