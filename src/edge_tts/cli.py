"""The edge-tts command line interface."""

import argparse
import asyncio
import codecs
import re
import sys
from typing import BinaryIO, Optional, TextIO

from tabulate import tabulate

from . import Communicate, SubMaker, list_voices
from .constants import DEFAULT_VOICE
from .progress import ProgressBar
from .text import remove_incompatible_characters
from .version import __version__


class CLIArgs(argparse.Namespace):
    """CLI arguments."""

    text: str
    file: str
    voice: str
    list_voices: bool
    rate: str
    volume: str
    pitch: str
    write_media: Optional[str]
    write_subtitles: Optional[str]
    proxy: Optional[str]
    no_progress: bool
    no_voice_check: bool


async def _print_voices(*, proxy: Optional[str]) -> None:
    """Print all available voices."""
    voices = await list_voices(proxy=proxy)
    voices = sorted(voices, key=lambda voice: voice["ShortName"])
    headers = ["Name", "Gender", "ContentCategories", "VoicePersonalities"]
    table = [
        [
            voice["ShortName"],
            voice["Gender"],
            ", ".join(voice["VoiceTag"]["ContentCategories"]),
            ", ".join(voice["VoiceTag"]["VoicePersonalities"]),
        ]
        for voice in voices
    ]
    print(tabulate(table, headers))


def _short_name_and_locale(voice: str) -> tuple[str, Optional[str]]:
    """
    Return the catalog short name and locale for a requested voice.

    Accepts both the short name (``pt-BR-FranciscaNeural``) and the long
    form TTSConfig also accepts (``Microsoft Server Speech Text to Speech
    Voice (pt-BR, FranciscaNeural)``). The locale is only used to suggest
    alternatives, so it is None when it cannot be parsed out.
    """
    long_match = re.fullmatch(
        r"Microsoft Server Speech Text to Speech Voice \(([^,]+), (.+)\)", voice
    )
    if long_match is not None:
        locale, name = long_match.groups()
        return f"{locale}-{name}", locale
    locale_match = re.match(r"^([a-z]{2,}(?:-[A-Z][a-z]{3})?-[A-Z]{2,})-", voice)
    locale = locale_match.group(1) if locale_match is not None else None
    return voice, locale


async def _validate_voice(voice: str, *, proxy: Optional[str]) -> None:
    """
    Fail before synthesis if the requested voice is not in the catalog.

    The service does not reject an unknown voice name: it silently renders
    the audio with a different voice instead (see #559), so a voice that
    disappears from the catalog changes the output without any error. The
    library API is left untouched; this preflight is CLI-only.

    If the catalog itself cannot be fetched, warn and continue: a failed
    fetch does not prove the voice is gone, and synthesis may still work.
    """
    try:
        voices = await list_voices(proxy=proxy)
    except Exception as error:  # pylint: disable=broad-exception-caught
        print(
            f"Warning: could not fetch the voice list to verify "
            f"'{voice}' ({error}). Continuing without the check; "
            f"use --no-voice-check to silence this warning.",
            file=sys.stderr,
        )
        return

    short_name, locale = _short_name_and_locale(voice)
    if any(entry["ShortName"] == short_name for entry in voices):
        return

    suggestions = sorted(
        entry["ShortName"] for entry in voices if entry["Locale"] == locale
    )
    if not suggestions and locale is not None:
        language = locale.split("-")[0]
        suggestions = sorted(
            entry["ShortName"]
            for entry in voices
            if entry["Locale"].split("-")[0] == language
        )
    message = (
        f"Error: voice '{short_name}' is not in the list of available "
        f"voices. The service would silently use a different voice "
        f"instead, so no audio was generated."
    )
    if suggestions:
        message += f"\nAvailable voices for {locale}:\n" + "\n".join(
            f"  {name}" for name in suggestions
        )
    message += (
        "\nRun with --list-voices to see every available voice, or pass "
        "--no-voice-check to skip this check."
    )
    raise SystemExit(message)
def _text_encoding(head: bytes) -> str:
    """Return the encoding of input text from its first bytes.

    Text is UTF-8 unless it starts with a UTF-16 or UTF-32 byte order mark.
    Windows PowerShell's `>` and Notepad's "UTF-16" options write UTF-16
    with one. A UTF-8 byte order mark is skipped.
    """
    # The UTF-32 LE mark starts with the UTF-16 LE one, so it goes first.
    if head.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return "utf-32"
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    return "utf-8-sig"


def _read_text(path: str) -> str:
    """Read the input once, including paths to pipes from shell process substitution."""
    if path in ("-", "/dev/stdin"):
        # Decode like --file, not in the locale encoding.
        data = sys.stdin.buffer.read()
        return data.decode(_text_encoding(data))

    with open(path, "rb") as file:
        data = file.read()
    # Preserve universal newlines from opening the file in text mode.
    return data.decode(_text_encoding(data)).replace("\r\n", "\n").replace("\r", "\n")


def _should_show_progress(args: CLIArgs) -> bool:
    """
    Decides whether to draw a progress bar for this run.

    The bar is drawn on stderr, so anything else that wants stderr wins, and
    there is no point drawing it when stderr is not a terminal.

    Args:
        args (CLIArgs): The parsed command line arguments.

    Returns:
        bool: True if the progress bar should be drawn.
    """
    if args.no_progress:
        return False
    if args.write_subtitles == "-":
        return False
    return sys.stderr.isatty()


def _confirm_terminal_output(args: CLIArgs) -> bool:
    """Ask before writing audio to a terminal. Return False if canceled."""
    try:
        # "-" writes to stdout too (see _run_tts), so it needs the same warning.
        if (
            sys.stdin.isatty()
            and sys.stdout.isatty()
            and args.write_media in (None, "-")
        ):
            print(
                "Warning: TTS output will be written to the terminal. "
                "Use --write-media to write to a file.\n"
                "Press Ctrl+C to cancel the operation. "
                "Press Enter to continue.",
                file=sys.stderr,
            )
            input()
    except KeyboardInterrupt:
        print("\nOperation canceled.", file=sys.stderr)
        return False
    return True


async def _run_tts(args: CLIArgs) -> None:
    """Run TTS after parsing arguments from command line."""
    if not args.no_voice_check:
      await _validate_voice(args.voice, proxy=args.proxy)

    communicate = Communicate(
        args.text,
        args.voice,
        rate=args.rate,
        volume=args.volume,
        pitch=args.pitch,
        proxy=args.proxy,
    )
    submaker = SubMaker()
    # The bar looks for the spoken text in the source text, so give it the text
    # the service is sent: control characters come back as spaces.
    progress = (
        ProgressBar(remove_incompatible_characters(args.text))
        if _should_show_progress(args)
        else None
    )
    audio_file: Optional[BinaryIO] = None
    sub_file: Optional[TextIO] = None
    try:
        audio_file = (
            open(args.write_media, "wb")
            if args.write_media is not None and args.write_media != "-"
            else sys.stdout.buffer
        )
        sub_file = (
            open(args.write_subtitles, "w", encoding="utf-8")
            if args.write_subtitles is not None and args.write_subtitles != "-"
            else None
        )
        if sub_file is None and args.write_subtitles == "-":
            sub_file = sys.stderr

        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
                if progress is not None:
                    progress.add_audio_bytes(len(chunk["data"]))
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                if sub_file is not None:
                    submaker.feed(chunk)
                if progress is not None:
                    progress.advance(chunk["text"])
                    progress.set_audio_timeline(
                        int(chunk["offset"] + chunk["duration"])
                    )
            if progress is not None:
                progress.render()

        if progress is not None:
            progress.finish()

        if sub_file is not None and sub_file is sys.stderr:
            # Encode as UTF-8 like --write-subtitles to a file, not in the
            # locale encoding (which escapes most scripts on Windows).
            sys.stderr.flush()
            sys.stderr.buffer.write(submaker.get_srt().encode("utf-8"))
            sys.stderr.flush()
        elif sub_file is not None:
            sub_file.write(submaker.get_srt())
    finally:
        # No-op if the run already completed; this is for the paths where it
        # did not, so a failed run does not leave a bar sitting at 99%.
        if progress is not None:
            progress.close()
        if audio_file is not None and audio_file is not sys.stdout.buffer:
            audio_file.close()
        if sub_file is not None and sub_file is not sys.stderr:
            sub_file.close()


def main() -> None:
    """Parse the arguments and run the requested operation."""
    parser = argparse.ArgumentParser(
        description="Text-to-speech using Microsoft Edge's online TTS service."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-t", "--text", help="what TTS will say")
    group.add_argument("-f", "--file", help="same as --text but read from file")
    parser.add_argument(
        "-v",
        "--voice",
        help=f"voice for TTS. Default: {DEFAULT_VOICE}",
        default=DEFAULT_VOICE,
    )
    group.add_argument(
        "-l",
        "--list-voices",
        help="lists available voices and exits",
        action="store_true",
    )
    parser.add_argument("--rate", help="set TTS rate. Default +0%%.", default="+0%")
    parser.add_argument("--volume", help="set TTS volume. Default +0%%.", default="+0%")
    parser.add_argument("--pitch", help="set TTS pitch. Default +0Hz.", default="+0Hz")
    parser.add_argument(
        "--write-media", help="send media output to file instead of stdout"
    )
    parser.add_argument(
        "--write-subtitles",
        help="write subtitles to a file, or '-' for stderr",
    )
    parser.add_argument("--proxy", help="use a proxy for TTS and voice list.")
    parser.add_argument(
        "--no-voice-check",
        help="do not verify that --voice exists before synthesis",
        action="store_true",
    )
    parser.add_argument(
        "--no-progress",
        help="do not show the progress bar on stderr",
        action="store_true",
    )
    parser.add_argument(
        "--version", action="version", version=f"edge-tts {__version__}"
    )
    args = parser.parse_args(namespace=CLIArgs())

    if args.list_voices:
        asyncio.run(_print_voices(proxy=args.proxy))
        return

    # Read the text and ask for confirmation before starting the event loop.
    # Since Python 3.11, asyncio.run() turns the first Ctrl+C into a
    # cancellation, which has no effect while a blocking read is waiting.
    try:
        if args.file is not None:
            args.text = _read_text(args.file)
    except KeyboardInterrupt:
        print("\nOperation canceled.", file=sys.stderr)
        return

    if args.text is not None and _confirm_terminal_output(args):
        asyncio.run(_run_tts(args))


if __name__ == "__main__":
    main()
