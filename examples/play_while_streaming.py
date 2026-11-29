#!/usr/bin/env python3
"""Start playback before synthesis finishes by piping chunks into mpv.

Useful for long texts or voice assistants, where waiting for the whole file
would add noticeable latency. Requires mpv on PATH.

    uv run examples/play_while_streaming.py "Text to read aloud"
"""

import shutil
import subprocess
import sys

import edge_tts

DEFAULT_TEXT = (
    "Audio starts playing as soon as the first chunk arrives, "
    "while the rest of this sentence is still being synthesized."
)
VOICE = "en-US-AndrewNeural"


def main() -> None:
    if shutil.which("mpv") is None:
        sys.exit("mpv is required: https://mpv.io/")

    text = " ".join(sys.argv[1:]) or DEFAULT_TEXT
    # "-" makes mpv read from stdin; --cache=no keeps it from buffering ahead.
    with subprocess.Popen(
        ["mpv", "--really-quiet", "--no-video", "--cache=no", "-"],
        stdin=subprocess.PIPE,
    ) as player:
        assert player.stdin is not None
        try:
            for chunk in edge_tts.Communicate(text, VOICE).stream_sync():
                if chunk["type"] == "audio":
                    player.stdin.write(chunk["data"])
                    player.stdin.flush()
        finally:
            player.stdin.close()


if __name__ == "__main__":
    main()
