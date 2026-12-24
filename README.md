# edge-tts

`edge-tts` lets you use Microsoft Edge's online text-to-speech service from Python, or from the command line with the `edge-tts` and `edge-playback` commands.

## Installation

    $ uv add edge-tts          # or: pip install edge-tts

To use only the commands, install them as a tool, or run them without installing:

    $ uv tool install edge-tts
    $ uvx edge-tts --text "Hello, world!" --write-media hello.mp3

## Command line

    $ edge-tts --text "Hello, world!" --write-media hello.mp3 --write-subtitles hello.srt

To play the speech back immediately, use `edge-playback`, which takes the same options except `--write-media`, `--write-subtitles` and `--list-voices`. It requires [mpv](https://mpv.io/), except on Windows.

    $ edge-playback --text "Hello, world!"

List the available voices with `--list-voices`, and pick one with `--voice`:

    $ edge-tts --voice ar-EG-SalmaNeural --text "مرحبا كيف حالك؟" --write-media hello.mp3

Voices come and go on the service. If you ask for a voice it no longer lists, the service can answer in a different voice without any error. Add `--check-voice` to stop with an `UnknownVoice` error instead.

Adjust the speech with `--rate`, `--volume` and `--pitch`. Write negative values with `=`, so they aren't read as options:

    $ edge-tts --rate=-50% --pitch=-5Hz --text "Hello, world!" --write-media hello.mp3

Run `edge-tts --help` for all options. Custom SSML isn't supported, because the service only accepts the SSML that Microsoft Edge itself generates.

## Python

```python
import edge_tts

edge_tts.Communicate("Hello, world!", "en-GB-SoniaNeural").save_sync("hello.mp3")
```

See [`examples/`](/examples/) for async usage, streaming, subtitles and voice selection.

## Troubleshooting

See [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) for common errors, such as `NoAudioReceived`, and how to deal with them.

## Development

```bash
uv sync                            # create the environment from uv.lock
uv run pre-commit install          # lint, format and type-check on every commit
uv run pytest
```

Releases are published to PyPI automatically when a GitHub release is created.
