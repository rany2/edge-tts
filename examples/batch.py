#!/usr/bin/env python3
"""Turn a text file into one MP3 per paragraph, concurrently and with retries.

    uv run examples/batch.py chapter.txt out/

Paragraphs are separated by blank lines. Files that already exist are skipped,
so an interrupted run can simply be restarted.
"""

import asyncio
import sys
from pathlib import Path

import aiohttp

import edge_tts
from edge_tts.exceptions import EdgeTTSException

VOICE = "en-US-EmmaNeural"
CONCURRENCY = 4  # keep this modest; the service throttles aggressive clients
ATTEMPTS = 3


async def synthesize(text: str, target: Path, limit: asyncio.Semaphore) -> bool:
    async with limit:
        for attempt in range(1, ATTEMPTS + 1):
            # Write to a temporary name so a failed attempt never leaves a
            # truncated file that a later run would mistake for a finished one.
            partial = target.with_suffix(".part")
            try:
                await edge_tts.Communicate(text, VOICE).save(str(partial))
                partial.replace(target)
                print(f"done    {target.name}")
                return True
            except (EdgeTTSException, aiohttp.ClientError, TimeoutError) as exc:
                partial.unlink(missing_ok=True)
                print(f"retry   {target.name} ({attempt}/{ATTEMPTS}): {exc!r}")
                await asyncio.sleep(2**attempt)
        print(f"failed  {target.name}")
        return False


async def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} INPUT.txt OUTPUT_DIR")
    source, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)

    paragraphs = [
        " ".join(p.split())
        for p in source.read_text(encoding="utf-8").split("\n\n")
        if p.strip()
    ]
    limit = asyncio.Semaphore(CONCURRENCY)
    jobs = []
    for number, text in enumerate(paragraphs, start=1):
        target = out_dir / f"{number:04d}.mp3"
        if target.exists():
            print(f"skip    {target.name}")
            continue
        jobs.append(synthesize(text, target, limit))

    results = await asyncio.gather(*jobs)
    if not all(results):
        sys.exit(f"{results.count(False)} of {len(results)} paragraphs failed")


if __name__ == "__main__":
    asyncio.run(main())
