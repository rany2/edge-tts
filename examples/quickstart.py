#!/usr/bin/env python3
"""Synthesize a sentence to an MP3 file, with and without voice adjustments.

uv run examples/quickstart.py
"""

import edge_tts

TEXT = "The quick brown fox jumps over the lazy dog."
VOICE = "en-US-AvaNeural"


def main() -> None:
    # The simplest possible call: text in, MP3 out. No event loop required.
    edge_tts.Communicate(TEXT, VOICE).save_sync("quickstart.mp3")

    # Rate and volume are relative percentages, pitch is a relative offset in
    # Hz. Each must carry an explicit sign.
    edge_tts.Communicate(
        TEXT, VOICE, rate="-25%", volume="+10%", pitch="-20Hz"
    ).save_sync("quickstart-slow-low.mp3")

    print("Wrote quickstart.mp3 and quickstart-slow-low.mp3")


if __name__ == "__main__":
    main()
