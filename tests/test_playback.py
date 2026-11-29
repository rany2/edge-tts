"""Tests for the edge-playback entrypoint."""

from unittest import mock

import pytest

from edge_playback.__main__ import _run_edge_tts


def _fake_popen(returncode: int) -> mock.MagicMock:
    popen = mock.MagicMock()
    popen.return_value.__enter__.return_value.returncode = returncode
    return popen


@pytest.mark.parametrize("returncode", [1, 2, -15])
def test_run_edge_tts_exits_on_child_failure(returncode: int) -> None:
    popen = _fake_popen(returncode)
    with (
        mock.patch("edge_playback.__main__.subprocess.Popen", popen),
        pytest.raises(SystemExit) as exc,
    ):
        _run_edge_tts("out.mp3", None, [])
    assert exc.value.code == 1


def test_run_edge_tts_returns_on_success() -> None:
    with mock.patch("edge_playback.__main__.subprocess.Popen", _fake_popen(0)):
        _run_edge_tts("out.mp3", None, [])
