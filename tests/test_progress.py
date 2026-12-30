"""Tests for edge_tts.progress."""

import io
import os

import pytest

from edge_tts.constants import MP3_BITRATE_BPS, TICKS_PER_SECOND
from edge_tts.progress import ProgressBar, format_bytes, format_time, render_bar

BYTES_PER_SECOND = MP3_BITRATE_BPS // 8


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _bar(text: str = "one two three four", **kwargs: object) -> ProgressBar:
    kwargs.setdefault("stream", io.StringIO())
    kwargs.setdefault("width", 60)
    return ProgressBar(text, **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "seconds, expected",
    [
        (0, "00:00"),
        (59.9, "00:59"),
        (61, "01:01"),
        (3600, "1:00:00"),
        (3725, "1:02:05"),
    ],
)
def test_format_time(seconds: float, expected: str) -> None:
    assert format_time(seconds) == expected


@pytest.mark.parametrize(
    "num_bytes, expected",
    [
        (0, "0KB"),
        (2048, "2KB"),
        (1024 * 1024, "1.0MB"),
        (3 * 1024 * 1024 // 2, "1.5MB"),
    ],
)
def test_format_bytes(num_bytes: int, expected: str) -> None:
    assert format_bytes(num_bytes) == expected


class TestRenderBar:
    @pytest.mark.parametrize("fraction", [0, 0.01, 0.33, 0.5, 0.999, 1, 1.5])
    def test_always_exact_width(self, fraction: float) -> None:
        assert len(render_bar(fraction, 10)) == 10

    def test_empty_and_full(self) -> None:
        assert render_bar(0, 4) == "    "
        assert render_bar(1, 4) == "████"

    def test_partial_block(self) -> None:
        assert render_bar(0.5 / 4, 4) == "▌   "


class TestProgressBar:
    def test_zero_before_any_boundary(self) -> None:
        progress = _bar()
        progress.add_audio_bytes(BYTES_PER_SECOND)
        assert progress.fraction == 0.0

    def test_extrapolates_total_from_text_fraction(self) -> None:
        progress = _bar("aaaa bbbb")  # 9 chars
        progress.advance("aaaa")  # cursor at 4 -> 4/9 of the text
        progress.set_audio_timeline(4 * TICKS_PER_SECOND)  # covers 4s of audio
        # Estimated total is 9s; 3s received.
        progress.add_audio_bytes(3 * BYTES_PER_SECOND)
        assert progress.fraction == pytest.approx(3 / 9)

    def test_fraction_never_decreases(self) -> None:
        progress = _bar("aaaa bbbb")
        progress.advance("aaaa")
        progress.set_audio_timeline(4 * TICKS_PER_SECOND)
        progress.add_audio_bytes(4 * BYTES_PER_SECOND)
        before = progress.fraction
        progress.set_audio_timeline(100 * TICKS_PER_SECOND)
        assert progress.fraction == before

    def test_advance_moves_forward_through_repeats(self) -> None:
        progress = _bar("a a a")
        progress.advance("a")
        progress.advance("a")
        assert progress.text_fraction == pytest.approx(3 / 5)
        progress.advance("missing")
        progress.advance("")
        assert progress.text_fraction == pytest.approx(3 / 5)

    def test_empty_text(self) -> None:
        assert _bar("").text_fraction == 0.0

    def test_render_is_throttled(self) -> None:
        clock = FakeClock()
        stream = io.StringIO()
        progress = _bar(stream=stream, time_fn=clock, min_interval=1.0)
        progress.render()
        progress.render()
        assert stream.getvalue().count("\r") == 1
        clock.now = 1.0
        progress.render()
        assert stream.getvalue().count("\r") == 2

    def test_rendered_line_fits_width(self) -> None:
        stream = io.StringIO()
        _bar(stream=stream, width=50).render()
        lines: list[str] = stream.getvalue().split("\r")[1:]
        assert all(len(line) == 50 for line in lines)

    def test_default_width_is_measured_on_the_stream(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Audio piped to a player: stdout is not a terminal, but the bar is
        # drawn on stderr, a 40 column terminal, so it must fit in that,
        # whatever COLUMNS says.
        def get_terminal_size(fd: int = 1) -> os.terminal_size:
            if fd == 2:
                return os.terminal_size((40, 24))
            raise OSError("not a terminal")

        class Stderr(io.StringIO):
            def fileno(self) -> int:
                return 2

        monkeypatch.setenv("COLUMNS", "80")
        monkeypatch.setattr(os, "get_terminal_size", get_terminal_size)
        stream = Stderr()
        ProgressBar("one two", stream=stream).render()
        assert [len(line) for line in stream.getvalue().split("\r")[1:]] == [39]

    def test_default_width_falls_back_when_stream_is_not_a_terminal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("COLUMNS", "50")
        stream = io.StringIO()
        ProgressBar("one two", stream=stream).render()
        assert [len(line) for line in stream.getvalue().split("\r")[1:]] == [49]

    def test_finish_shows_100_percent_once(self) -> None:
        stream = io.StringIO()
        progress = _bar("one", stream=stream, min_interval=0)
        progress.advance("one")
        progress.set_audio_timeline(TICKS_PER_SECOND)
        progress.add_audio_bytes(BYTES_PER_SECOND)
        progress.render()
        assert "100%" not in stream.getvalue()
        progress.finish()
        progress.finish()
        progress.close()
        progress.render()
        assert stream.getvalue().count("100%") == 1
        assert stream.getvalue().endswith("\n")

    def test_close_after_render_ends_line_without_completing(self) -> None:
        stream = io.StringIO()
        progress = _bar("one two", stream=stream, min_interval=0)
        progress.advance("one")
        progress.set_audio_timeline(TICKS_PER_SECOND)
        # More audio arrived than the first boundary predicted.
        progress.add_audio_bytes(3 * BYTES_PER_SECOND)
        progress.render()
        progress.close()
        progress.render()
        assert stream.getvalue().endswith("\n")
        assert "99%" in stream.getvalue()
        assert "100%" not in stream.getvalue()

    def test_close_without_render_writes_nothing(self) -> None:
        stream = io.StringIO()
        _bar(stream=stream).close()
        assert stream.getvalue() == ""
