"""Main entrypoint for the edge-playback package."""

import argparse
import os
import subprocess
import sys
import sysconfig
import tempfile
from shutil import which
from typing import Optional

from .util import pr_err

# edge-playback writes the audio (and subtitles) to temporary files itself,
# so these edge-tts options cannot be passed through: argparse keeps the last
# occurrence, the temporary file would stay empty, and nothing would play.
_OUTPUT_OPTIONS = ("--write-media", "--write-subtitles")


def _reject_output_options(
    parser: argparse.ArgumentParser, tts_args: list[str]
) -> None:
    for arg in tts_args:
        if arg == "--":
            break
        name = arg.split("=", 1)[0]
        # edge-tts accepts unambiguous abbreviations, e.g. --write-m.
        matches = [option for option in _OUTPUT_OPTIONS if option.startswith(name)]
        if name.startswith("--") and len(matches) == 1:
            parser.error(
                f"edge-playback does not take {matches[0]}; "
                "use edge-tts to write the audio to a file"
            )


def _parse_args() -> tuple[bool, list[str]]:
    parser = argparse.ArgumentParser(
        prog="edge-playback",
        description="Speak text using Microsoft Edge's online text-to-speech API",
        epilog="See `edge-tts` for additional arguments",
    )
    parser.add_argument(
        "--mpv",
        action="store_true",
        help="Use mpv to play audio. By default, false on Windows and true on all other platforms",
    )
    args, tts_args = parser.parse_known_args()
    _reject_output_options(parser, tts_args)
    use_mpv = sys.platform != "win32" or args.mpv
    return use_mpv, tts_args


def _find_edge_tts() -> Optional[str]:
    # Prefer the edge-tts installed alongside this package: its directory is
    # not on PATH when edge-playback is run from a virtual environment that
    # is not activated, and PATH may lead to a different version.
    return which("edge-tts", path=sysconfig.get_path("scripts")) or which("edge-tts")


def _check_deps(use_mpv: bool) -> str:
    """Return the path of edge-tts, or exit if a dependency is missing."""
    edge_tts = _find_edge_tts()
    missing = []
    if edge_tts is None:
        missing.append("edge-tts")
    if use_mpv and not which("mpv"):
        missing.append("mpv")

    for dep in missing:
        pr_err(f"{dep} is not installed.")
    if edge_tts is None or missing:
        pr_err("Please install the missing dependencies.")
        sys.exit(1)

    return edge_tts


def _create_temp_files(
    use_mpv: bool, mp3_fname: Optional[str], srt_fname: Optional[str], debug: bool
) -> tuple[str, Optional[str]]:
    media = subtitle = None
    if not mp3_fname:
        media = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
        media.close()
        mp3_fname = media.name
        if debug:
            print(f"Media file: {mp3_fname}")

    if not srt_fname and use_mpv:
        subtitle = tempfile.NamedTemporaryFile(suffix=".srt", delete=False)
        subtitle.close()
        srt_fname = subtitle.name

    if debug and srt_fname:
        print(f"Subtitle file: {srt_fname}\n")

    return mp3_fname, srt_fname


def _run_edge_tts(
    edge_tts: str, mp3_fname: str, srt_fname: Optional[str], tts_args: list[str]
) -> None:
    edge_tts_cmd = [edge_tts, f"--write-media={mp3_fname}"]
    if srt_fname:
        edge_tts_cmd.append(f"--write-subtitles={srt_fname}")
    edge_tts_cmd = edge_tts_cmd + tts_args
    with subprocess.Popen(edge_tts_cmd) as process:
        process.communicate()
    if process.returncode != 0:
        sys.exit(1)


def _play_media(use_mpv: bool, mp3_fname: str, srt_fname: Optional[str]) -> None:
    if sys.platform == "win32" and not use_mpv:
        # pylint: disable-next=import-outside-toplevel
        from .win32_playback import play_mp3_win32

        play_mp3_win32(mp3_fname)
        return

    mpv_cmd = [
        "mpv",
        "--msg-level=all=error,statusline=status",
    ]
    if sys.platform == "darwin":
        # Work around mpv's CoreAudio channel layout failure on macOS 27.
        mpv_cmd.extend(["--audio-channels=stereo", "--audio-format=float"])
    if srt_fname:
        mpv_cmd.append(f"--sub-file={srt_fname}")
    mpv_cmd.append(mp3_fname)
    with subprocess.Popen(mpv_cmd) as process:
        process.communicate()
    if process.returncode != 0:
        sys.exit(1)


def _cleanup(mp3_fname: Optional[str], srt_fname: Optional[str], keep: bool) -> None:
    if keep and mp3_fname is not None:
        print(f"\nKeeping temporary files: {mp3_fname}", end="")
        if srt_fname:
            print(f" and {srt_fname}", end="")
        print()
        return

    if mp3_fname is not None and os.path.exists(mp3_fname):
        os.unlink(mp3_fname)
    if srt_fname is not None and os.path.exists(srt_fname):
        os.unlink(srt_fname)


def _main() -> None:
    use_mpv, tts_args = _parse_args()
    edge_tts = _check_deps(use_mpv)

    debug = os.environ.get("EDGE_PLAYBACK_DEBUG") is not None
    keep = os.environ.get("EDGE_PLAYBACK_KEEP_TEMP") is not None
    mp3_fname = os.environ.get("EDGE_PLAYBACK_MP3_FILE")
    srt_fname = os.environ.get("EDGE_PLAYBACK_SRT_FILE")

    try:
        mp3_fname, srt_fname = _create_temp_files(use_mpv, mp3_fname, srt_fname, debug)
        _run_edge_tts(edge_tts, mp3_fname, srt_fname, tts_args)
        # Nothing to play, e.g. for --version or an empty text.
        if os.path.exists(mp3_fname) and os.path.getsize(mp3_fname) > 0:
            _play_media(use_mpv, mp3_fname, srt_fname)
    finally:
        _cleanup(mp3_fname, srt_fname, keep)


if __name__ == "__main__":
    _main()
