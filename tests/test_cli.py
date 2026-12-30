"""Tests for the command line interface in edge_tts.cli."""

import asyncio
import io
import os
import signal
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Optional
from unittest import mock

import pytest

from edge_tts.cli import (
    CLIArgs,
    _confirm_terminal_output,
    _run_tts,
    _should_show_progress,
    main,
)
from edge_tts.exceptions import NoAudioReceived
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


class TestConfirmTerminalOutput:
    @pytest.mark.parametrize("write_media", [None, "-"])
    def test_warns_before_writing_audio_to_terminal(
        self, write_media: Optional[str], capsys: pytest.CaptureFixture[str]
    ) -> None:
        # "--write-media -" writes to stdout just like omitting the option,
        # so it must not bypass the binary-output-to-terminal warning.
        args = _make_args(write_media=write_media)
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("sys.stdout.isatty", return_value=True),
            mock.patch("builtins.input", return_value="") as confirm,
        ):
            assert _confirm_terminal_output(args) is True
        confirm.assert_called_once_with()
        assert "written to the terminal" in capsys.readouterr().err

    def test_no_warning_when_writing_to_a_file(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        args = _make_args(write_media="hello.mp3")
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("sys.stdout.isatty", return_value=True),
            mock.patch("builtins.input") as confirm,
        ):
            assert _confirm_terminal_output(args) is True
        confirm.assert_not_called()
        assert capsys.readouterr().err == ""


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
    ):
        main()
    assert run_tts.call_args.args[0].text == text


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-16-be", "utf-32"])
@pytest.mark.parametrize("source", ["file", "stdin"])
def test_byte_order_mark_selects_the_encoding(
    tmp_path: Path, source: str, encoding: str
) -> None:
    # Windows PowerShell's `>` writes UTF-16 with a byte order mark, and
    # Notepad can write UTF-8 with one. The mark is not part of the text.
    text = "Olá, coração e ação"
    data = text.encode(encoding)
    if encoding == "utf-16-be":
        data = b"\xfe\xff" + data
    path = tmp_path / "text.txt"
    path.write_bytes(data)
    stdin = io.TextIOWrapper(io.BytesIO(data), encoding="cp1252")
    run_tts = mock.AsyncMock()
    argv = ["edge-tts", "-f", str(path) if source == "file" else "-"]
    with (
        mock.patch("sys.argv", argv),
        mock.patch("sys.stdin", stdin),
        mock.patch("edge_tts.cli._run_tts", run_tts),
    ):
        main()
    assert run_tts.call_args.args[0].text == text


def test_file_can_be_a_pipe() -> None:
    # Process substitution (e.g. -f <(cat text.txt)) gives the CLI a path
    # whose contents cannot be read again after checking the byte order mark.
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as pipe:
        with os.fdopen(write_fd, "wb") as writer:
            writer.write("Olá\r\n世界\r".encode("utf-16"))
        run_tts = mock.AsyncMock()
        with (
            mock.patch("sys.argv", ["edge-tts", "-f", "pipe"]),
            mock.patch("builtins.open", return_value=pipe),
            mock.patch("edge_tts.cli._run_tts", run_tts),
        ):
            main()
    assert run_tts.call_args.args[0].text == "Olá\n世界\n"


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["--text", "hello"], id="confirmation"),
        pytest.param(["--file", "-"], id="stdin"),
    ],
)
def test_first_ctrl_c_interrupts_blocking_read(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    # Since Python 3.11, a blocking read inside asyncio.run() doesn't see the
    # first Ctrl+C.
    def ctrl_c() -> bytes:
        signal.raise_signal(signal.SIGINT)
        return b"not interrupted"

    stdin = mock.MagicMock()
    stdin.isatty.return_value = True
    stdin.buffer.read.side_effect = ctrl_c
    run_tts = mock.AsyncMock()
    with (
        mock.patch("sys.argv", ["edge-tts", *argv]),
        mock.patch("sys.stdin", stdin),
        mock.patch("sys.stdout.isatty", return_value=True),
        mock.patch("builtins.input", side_effect=ctrl_c),
        mock.patch("edge_tts.cli._run_tts", run_tts),
    ):
        main()
    run_tts.assert_not_called()
    err = capsys.readouterr().err
    assert err.endswith("\nOperation canceled.\n")
    assert "Traceback" not in err


def test_progress_follows_text_with_control_characters(tmp_path: Path) -> None:
    # The service is sent the text after remove_incompatible_characters(), so
    # a vertical tab (common in OCR-ed PDFs) comes back as a space in the
    # boundary text. The bar must search the same text or it never advances.
    bars: list[ProgressBar] = []

    class RecordingBar(ProgressBar):
        def __init__(self, text: str) -> None:
            super().__init__(text, stream=io.StringIO(), width=40)
            bars.append(self)

    async def fake_stream(_self: object) -> AsyncIterator[TTSChunk]:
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


def test_failed_run_preserves_existing_output_files(tmp_path: Path) -> None:
    # A run that fails before producing audio must not truncate the
    # media/subtitle files left by an earlier run.
    async def stream(chunks: list[TTSChunk]) -> AsyncIterator[TTSChunk]:
        for chunk in chunks:
            yield chunk
        raise NoAudioReceived("no audio")

    media = tmp_path / "hello.mp3"
    subs = tmp_path / "hello.srt"
    media.write_bytes(b"old audio")
    subs.write_text("old subtitles\n", encoding="utf-8")
    args = _make_args(write_media=str(media), write_subtitles=str(subs))
    with mock.patch("edge_tts.cli.Communicate") as communicate:
        communicate.return_value.stream.return_value = stream([])
        with pytest.raises(NoAudioReceived):
            asyncio.run(_run_tts(args))

    assert media.read_bytes() == b"old audio"
    assert subs.read_text(encoding="utf-8") == "old subtitles\n"


def test_successful_run_replaces_existing_output_files(tmp_path: Path) -> None:
    async def stream() -> AsyncIterator[TTSChunk]:
        yield {
            "type": "SentenceBoundary",
            "text": "hello",
            "offset": 0,
            "duration": 1000,
        }
        yield {"type": "audio", "data": b"new audio"}

    media = tmp_path / "hello.mp3"
    subs = tmp_path / "hello.srt"
    media.write_bytes(b"old audio that is longer than the new audio")
    subs.write_text("old subtitles\n", encoding="utf-8")
    args = _make_args(write_media=str(media), write_subtitles=str(subs))
    with mock.patch("edge_tts.cli.Communicate") as communicate:
        communicate.return_value.stream.return_value = stream()
        asyncio.run(_run_tts(args))

    assert media.read_bytes() == b"new audio"
    assert "hello" in subs.read_text(encoding="utf-8")
    assert "old subtitles" not in subs.read_text(encoding="utf-8")
