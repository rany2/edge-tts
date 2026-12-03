"""Tests for the command line interface in edge_tts.cli."""

import asyncio
import io
from collections.abc import AsyncGenerator
from pathlib import Path
from unittest import mock

import pytest

from edge_tts.cli import CLIArgs, _run_tts, _should_show_progress, amain
from edge_tts.progress import ProgressBar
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


def test_progress_follows_text_with_control_characters(tmp_path: Path) -> None:
    # The service is sent the text after remove_incompatible_characters(), so
    # a vertical tab (common in OCR-ed PDFs) comes back as a space in the
    # boundary text. The bar must search the same text or it never advances.
    bars: list[ProgressBar] = []

    class RecordingBar(ProgressBar):
        def __init__(self, text: str) -> None:
            super().__init__(text, stream=io.StringIO(), width=40)
            bars.append(self)

    async def fake_stream(_self: object) -> AsyncGenerator[TTSChunk, None]:
        yield {
            "type": "SentenceBoundary",
            "offset": 0,
            "duration": 10_000_000,
            "text": "Hello world.",
        }
        yield {"type": "audio", "data": b"\0" * 100}

    args = _make_args(text="Hello\vworld.", write_media=str(tmp_path / "out.mp3"))
    with (
        mock.patch("edge_tts.cli.ProgressBar", RecordingBar),
        mock.patch("edge_tts.cli._should_show_progress", return_value=True),
        mock.patch("edge_tts.cli.Communicate.stream", fake_stream),
    ):
        asyncio.run(_run_tts(args))
    assert bars[0].text_fraction == 1.0
