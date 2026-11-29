#!/usr/bin/env python3
"""Write an MP3 and a matching SRT file in a single request.

uv run examples/subtitles.py                # one cue per sentence
uv run examples/subtitles.py --words        # one cue per word (karaoke style)
"""

import asyncio
import sys
from typing import Literal

import edge_tts

TEXT = (
    "Edge TTS returns timing information alongside the audio. "
    "SubMaker turns those boundary events into subtitles. "
    "Pick sentence boundaries for captions, or word boundaries for highlighting."
)
VOICE = "en-GB-SoniaNeural"


async def main() -> None:
    boundary: Literal["WordBoundary", "SentenceBoundary"] = (
        "WordBoundary" if "--words" in sys.argv[1:] else "SentenceBoundary"
    )
    communicate = edge_tts.Communicate(TEXT, VOICE, boundary=boundary)
    submaker = edge_tts.SubMaker()

    # stream() yields audio chunks interleaved with boundary events, so audio
    # and subtitles come from the same request and are always in sync.
    with open("subtitles.mp3", "wb") as audio:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio.write(chunk["data"])
            elif chunk["type"] == boundary:
                submaker.feed(chunk)

    with open("subtitles.srt", "w", encoding="utf-8") as srt:
        srt.write(submaker.get_srt())

    print(f"Wrote subtitles.mp3 and subtitles.srt ({len(submaker.cues)} cues)")


if __name__ == "__main__":
    asyncio.run(main())
