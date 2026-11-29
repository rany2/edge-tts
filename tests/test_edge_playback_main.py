"""Tests for the edge_playback command line entrypoint."""

from unittest import mock

import pytest

from edge_playback.__main__ import _run_edge_tts


def _fake_popen(returncode: int) -> mock.MagicMock:
    popen = mock.MagicMock()
    popen.return_value.__enter__.return_value.returncode = returncode
    return popen


def test_run_edge_tts_propagates_child_failure() -> None:
    with (
        mock.patch("edge_playback.__main__.subprocess.Popen", _fake_popen(2)),
        pytest.raises(SystemExit) as exc,
    ):
        _run_edge_tts("out.mp3", None, [])

    assert exc.value.code == 2


def test_run_edge_tts_returns_on_success() -> None:
    with mock.patch("edge_playback.__main__.subprocess.Popen", _fake_popen(0)):
        _run_edge_tts("out.mp3", None, [])
