"""Tests for the edge-playback entrypoint."""

import os
import sys
from pathlib import Path
from typing import Optional
from unittest import mock

import pytest

from edge_playback.__main__ import _check_deps, _main, _play_media, _run_edge_tts


def _fake_popen(returncode: int) -> mock.MagicMock:
    popen = mock.MagicMock()
    popen.return_value.__enter__.return_value.returncode = returncode
    return popen


def _install(directory: Path, name: str) -> str:
    directory.mkdir(exist_ok=True)
    path = directory / (f"{name}.exe" if sys.platform == "win32" else name)
    path.touch()
    path.chmod(0o755)
    return str(path)


@pytest.fixture(name="dirs")
def fixture_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """The scripts directory of the environment, and the only one on PATH."""
    scripts, on_path = tmp_path / "scripts", tmp_path / "on_path"
    monkeypatch.setattr(
        "edge_playback.__main__.sysconfig.get_path", lambda _name: str(scripts)
    )
    monkeypatch.setenv("PATH", str(on_path))
    if sys.platform == "win32":
        # shutil.which uses the extension's spelling from PATHEXT.
        monkeypatch.setenv("PATHEXT", ".EXE")
    return scripts, on_path


def test_check_deps_prefers_edge_tts_from_same_environment(
    dirs: tuple[Path, Path],
) -> None:
    scripts, on_path = dirs
    expected = _install(scripts, "edge-tts")
    _install(on_path, "edge-tts")
    assert os.path.samefile(_check_deps(use_mpv=False), expected)


def test_check_deps_falls_back_to_path(dirs: tuple[Path, Path]) -> None:
    _, on_path = dirs
    expected = _install(on_path, "edge-tts")
    _install(on_path, "mpv")
    assert os.path.samefile(_check_deps(use_mpv=True), expected)


@pytest.mark.parametrize("installed", ["edge-tts", "mpv", None])
def test_check_deps_reports_missing(
    dirs: tuple[Path, Path],
    capsys: pytest.CaptureFixture[str],
    installed: Optional[str],
) -> None:
    if installed is not None:
        _install(dirs[1], installed)
    with pytest.raises(SystemExit) as exc:
        _check_deps(use_mpv=True)
    assert exc.value.code == 1
    err = capsys.readouterr().err
    for dep in ("edge-tts", "mpv"):
        assert (f"{dep} is not installed." in err) == (dep != installed)


@pytest.mark.parametrize("returncode", [1, 2, -15])
def test_run_edge_tts_exits_on_child_failure(returncode: int) -> None:
    popen = _fake_popen(returncode)
    with (
        mock.patch("edge_playback.__main__.subprocess.Popen", popen),
        pytest.raises(SystemExit) as exc,
    ):
        _run_edge_tts("edge-tts", "out.mp3", None, [])
    assert exc.value.code == 1


def test_run_edge_tts_returns_on_success() -> None:
    with mock.patch("edge_playback.__main__.subprocess.Popen", _fake_popen(0)):
        _run_edge_tts("edge-tts", "out.mp3", None, [])


@pytest.mark.parametrize("returncode", [1, 2, -15])
def test_play_media_exits_on_player_failure(returncode: int) -> None:
    popen = _fake_popen(returncode)
    with (
        mock.patch("edge_playback.__main__.subprocess.Popen", popen),
        pytest.raises(SystemExit) as exc,
    ):
        _play_media(True, "out.mp3", None)
    assert exc.value.code == 1


def test_play_media_returns_on_success() -> None:
    with mock.patch("edge_playback.__main__.subprocess.Popen", _fake_popen(0)):
        _play_media(True, "out.mp3", None)


@pytest.mark.parametrize("audio", [b"", b"audio"])
def test_main_plays_only_when_there_is_audio(audio: bytes) -> None:
    media: list[str] = []

    def run_edge_tts(_edge_tts: str, mp3_fname: str, *_args: object) -> None:
        media.append(mp3_fname)
        Path(mp3_fname).write_bytes(audio)

    with (
        mock.patch("sys.argv", ["edge-playback", "--text", "hi"]),
        mock.patch("edge_playback.__main__._check_deps", return_value="edge-tts"),
        mock.patch("edge_playback.__main__._run_edge_tts", run_edge_tts),
        mock.patch("edge_playback.__main__._play_media") as play,
    ):
        _main()
    assert play.called == bool(audio)
    assert not os.path.exists(media[0])


@pytest.mark.parametrize("run", [_run_edge_tts, _play_media])
def test_ctrl_c_terminates_the_child(run: object) -> None:
    popen = _fake_popen(0)
    process = popen.return_value.__enter__.return_value
    process.communicate.side_effect = KeyboardInterrupt
    with (
        mock.patch("edge_playback.__main__.subprocess.Popen", popen),
        pytest.raises(KeyboardInterrupt),
    ):
        if run is _run_edge_tts:
            _run_edge_tts("edge-tts", "out.mp3", None, [])
        else:
            _play_media(True, "out.mp3", None)
    process.terminate.assert_called_once_with()
    process.wait.assert_called_once_with()


def test_main_ctrl_c_exits_130_and_cleans_up(
    capsys: pytest.CaptureFixture[str],
) -> None:
    media: list[str] = []

    def ctrl_c(_edge_tts: str, mp3_fname: str, *_args: object) -> None:
        media.append(mp3_fname)
        raise KeyboardInterrupt

    with (
        mock.patch("sys.argv", ["edge-playback", "--text", "hi"]),
        mock.patch("edge_playback.__main__._check_deps", return_value="edge-tts"),
        mock.patch("edge_playback.__main__._run_edge_tts", ctrl_c),
        pytest.raises(SystemExit) as exc,
    ):
        _main()
    assert exc.value.code == 130
    assert capsys.readouterr().err.endswith("\nOperation canceled.\n")
    assert not os.path.exists(media[0])
