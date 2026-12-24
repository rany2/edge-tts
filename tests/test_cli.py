"""Tests for the command line interface in edge_tts.cli."""

import asyncio
import io
from collections.abc import AsyncIterator
from pathlib import Path
from unittest import mock

import pytest

from edge_tts.cli import CLIArgs, _run_tts, _should_show_progress, amain
from edge_tts.typing import TTSChunk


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
    args.check_voice = False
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


def test_check_voice_is_passed_to_communicate() -> None:
    async def stream() -> AsyncIterator[TTSChunk]:
        empty: list[TTSChunk] = []
        for chunk in empty:
            yield chunk

    with mock.patch("edge_tts.cli.Communicate") as communicate:
        communicate.return_value.stream.return_value = stream()
        asyncio.run(_run_tts(_make_args(check_voice=True)))
    assert communicate.call_args.kwargs["check_voice"] is True


def test_check_voice_flag_parsed() -> None:
    run_tts = mock.AsyncMock()
    with (
        mock.patch("sys.argv", ["edge-tts", "--check-voice", "-t", "hello"]),
        mock.patch("edge_tts.cli._run_tts", run_tts),
    ):
        asyncio.run(amain())
    assert run_tts.call_args.args[0].check_voice is True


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
    ):
        asyncio.run(amain())
    assert run_tts.call_args.args[0].text == text
