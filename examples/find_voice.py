#!/usr/bin/env python3
"""Browse the voice catalogue and pick a voice by its attributes.

uv run examples/find_voice.py            # list every locale and its voices
uv run examples/find_voice.py fr-CA      # show the voices for one locale
"""

import asyncio
import sys
from collections import defaultdict

import edge_tts


async def main() -> None:
    voices = await edge_tts.VoicesManager.create()

    if len(sys.argv) < 2:
        by_locale: dict[str, list[str]] = defaultdict(list)
        for voice in voices.voices:
            by_locale[voice["Locale"]].append(voice["ShortName"])
        for locale in sorted(by_locale):
            print(f"{locale:<12} {', '.join(sorted(by_locale[locale]))}")
        return

    locale = sys.argv[1]
    # find() matches on any combination of Gender, Locale, Language (the part
    # of the locale before the dash), Name and ShortName.
    matches = voices.find(Locale=locale)
    if not matches:
        sys.exit(f"No voices for {locale!r}; run without arguments to list them.")

    for voice in matches:
        personalities = ", ".join(voice["VoiceTag"]["VoicePersonalities"])
        print(f"{voice['ShortName']:<36} {voice['Gender']:<7} {personalities}")

    # Prefer a female voice when there is one, otherwise take the first match.
    female = voices.find(Locale=locale, Gender="Female")
    chosen = (female or matches)[0]["ShortName"]

    output = f"sample-{locale}.mp3"
    await edge_tts.Communicate(f"This is {chosen}.", chosen).save(output)
    print(f"\nWrote a sample of {chosen} to {output}")


if __name__ == "__main__":
    asyncio.run(main())
