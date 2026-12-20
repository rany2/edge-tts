"""Tests for the command line interface in edge_tts.cli."""

import asyncio
import io
from collections.abc import AsyncIterator
from pathlib import Path
from unittest import mock

import pytest

from edge_tts.cli import (
    CLIArgs,
    _run_tts,
    _should_show_progress,
    _validate_voice,
    amain,
)
from edge_tts.typing import TTSChunk, Voice


def _make_args(**overrides: object) -> CLIArgs:
    args = CLIArgs()
    args.text = "hello"
    args.voice = "en-US-EmmaMultilingualNeural"
    args.rate = "+0%"
    args.volume = "+0%"
    args.pitch = "+0Hz"
    args.proxy = None
    args.write_media = None
    args.write_subtitles = None
    args.no_progress = True
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


class TestShouldShowProgress:
    def test_disabled_by_flag(self) -> None:
        with mock.patch("sys.stderr.isatty", return_value=True):
            assert not _should_show_progress(_make_args(no_progress=True))

    def test_disabled_when_subtitles_go_to_stderr(self) -> None:
        args = _make_args(no_progress=False, write_subtitles="-")
        with mock.patch("sys.stderr.isatty", return_value=True):
            assert not _should_show_progress(args)

    @pytest.mark.parametrize("tty", [True, False])
    def test_follows_stderr_tty(self, tty: bool) -> None:
        with mock.patch("sys.stderr.isatty", return_value=tty):
            assert _should_show_progress(_make_args(no_progress=False)) is tty


@pytest.mark.parametrize("field", ["write_media", "write_subtitles"])
def test_output_open_failure_preserves_original_error(
    field: str, tmp_path: Path
) -> None:
    # Regression test for #520: opening a directory for writing must surface
    # the real OSError rather than an unrelated error from cleanup.
    with pytest.raises(OSError):
        asyncio.run(_run_tts(_make_args(**{field: str(tmp_path)})))


def test_audio_only_keeps_progress_without_collecting_subtitles(tmp_path: Path) -> None:
    async def stream() -> AsyncIterator[TTSChunk]:
        yield {"type": "WordBoundary", "text": "hello", "offset": 0, "duration": 1000}
        yield {"type": "audio", "data": b"audio"}

    media = tmp_path / "hello.mp3"
    args = _make_args(write_media=str(media), no_progress=False)
    with (
        mock.patch("edge_tts.cli.Communicate") as communicate,
        mock.patch("edge_tts.cli.SubMaker.feed") as feed,
        mock.patch("edge_tts.cli.ProgressBar") as progress,
        mock.patch("sys.stderr.isatty", return_value=True),
    ):
        communicate.return_value.stream.return_value = stream()
        asyncio.run(_run_tts(args))

    assert media.read_bytes() == b"audio"
    progress.return_value.advance.assert_called_once_with("hello")
    progress.return_value.set_audio_timeline.assert_called_once_with(1000)
    feed.assert_not_called()


@pytest.mark.parametrize("source", ["-", "/dev/stdin"])
def test_stdin_is_read_as_utf8(source: str) -> None:
    # Like --file, piped text is UTF-8 whatever the locale's encoding is
    # (cp1252 on many Windows systems, which garbles or rejects it).
    text = "مرحبا café 你好"
    stdin = io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="cp1252")
    run_tts = mock.AsyncMock()
    with (
        mock.patch("sys.argv", ["edge-tts", "-f", source]),
        mock.patch("sys.stdin", stdin),
        mock.patch("edge_tts.cli._run_tts", run_tts),
        mock.patch("edge_tts.cli._validate_voice", mock.AsyncMock()),
    ):
        asyncio.run(amain())
    assert run_tts.call_args.args[0].text == text


def _catalog_voice(short_name: str, locale: str) -> Voice:
    return {
        "Name": short_name,
        "ShortName": short_name,
        "Gender": "Female",
        "Locale": locale,
        "SuggestedCodec": "audio-24khz-48kbitrate-mono-mp3",
        "FriendlyName": short_name,
        "Status": "GA",
        "VoiceTag": {"ContentCategories": [], "VoicePersonalities": []},
    }


_CATALOG = [
    _catalog_voice("pt-BR-AntonioNeural", "pt-BR"),
    _catalog_voice("pt-BR-FranciscaNeural", "pt-BR"),
    _catalog_voice("en-US-EmmaMultilingualNeural", "en-US"),
]


class TestValidateVoice:
    """Regression tests for #559: unknown voices must not fall back silently."""

    def test_known_voice_passes(self) -> None:
        with mock.patch(
            "edge_tts.cli.list_voices", mock.AsyncMock(return_value=_CATALOG)
        ):
            asyncio.run(_validate_voice("pt-BR-FranciscaNeural", proxy=None))

    def test_unknown_voice_fails_with_same_locale_suggestions(self) -> None:
        with mock.patch(
            "edge_tts.cli.list_voices", mock.AsyncMock(return_value=_CATALOG)
        ), pytest.raises(SystemExit) as excinfo:
            asyncio.run(
                _validate_voice("pt-BR-ThalitaMultilingualNeural", proxy=None)
            )
        message = str(excinfo.value)
        assert "pt-BR-ThalitaMultilingualNeural" in message
        assert "pt-BR-AntonioNeural" in message
        assert "pt-BR-FranciscaNeural" in message
        assert "en-US-EmmaMultilingualNeural" not in message

    def test_unknown_locale_still_fails_cleanly(self) -> None:
        with mock.patch(
            "edge_tts.cli.list_voices", mock.AsyncMock(return_value=_CATALOG)
        ), pytest.raises(SystemExit) as excinfo:
            asyncio.run(_validate_voice("xx-YY-NobodyNeural", proxy=None))
        assert "xx-YY-NobodyNeural" in str(excinfo.value)

    def test_long_form_name_is_checked_by_short_name(self) -> None:
        long_form = (
            "Microsoft Server Speech Text to Speech Voice "
            "(pt-BR, FranciscaNeural)"
        )
        with mock.patch(
            "edge_tts.cli.list_voices", mock.AsyncMock(return_value=_CATALOG)
        ):
            asyncio.run(_validate_voice(long_form, proxy=None))

    def test_catalog_fetch_failure_warns_and_continues(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fetch = mock.AsyncMock(side_effect=OSError("network unreachable"))
        with mock.patch("edge_tts.cli.list_voices", fetch):
            asyncio.run(_validate_voice("pt-BR-FranciscaNeural", proxy=None))
        assert "could not fetch the voice list" in capsys.readouterr().err

    def test_proxy_is_passed_through(self) -> None:
        fetch = mock.AsyncMock(return_value=_CATALOG)
        with mock.patch("edge_tts.cli.list_voices", fetch):
            asyncio.run(
                _validate_voice("pt-BR-FranciscaNeural", proxy="http://proxy:8080")
            )
        fetch.assert_awaited_once_with(proxy="http://proxy:8080")


def test_amain_rejects_unknown_voice_before_synthesis() -> None:
    run_tts = mock.AsyncMock()
    with (
        mock.patch(
            "sys.argv",
            ["edge-tts", "-t", "hello", "-v", "pt-BR-ThalitaMultilingualNeural"],
        ),
        mock.patch(
            "edge_tts.cli.list_voices", mock.AsyncMock(return_value=_CATALOG)
        ),
        mock.patch("edge_tts.cli._run_tts", run_tts),
        pytest.raises(SystemExit),
    ):
        asyncio.run(amain())
    run_tts.assert_not_called()


def test_amain_no_voice_check_skips_catalog_fetch() -> None:
    run_tts = mock.AsyncMock()
    fetch = mock.AsyncMock(return_value=_CATALOG)
    with (
        mock.patch(
            "sys.argv",
            [
                "edge-tts",
                "-t",
                "hello",
                "-v",
                "pt-BR-ThalitaMultilingualNeural",
                "--no-voice-check",
            ],
        ),
        mock.patch("edge_tts.cli.list_voices", fetch),
        mock.patch("edge_tts.cli._run_tts", run_tts),
    ):
        asyncio.run(amain())
    fetch.assert_not_called()
    run_tts.assert_awaited_once()
