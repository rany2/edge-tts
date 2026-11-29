# Examples

Each script is self-contained and runs from the repository root with `uv run`
(or with plain `python` once `edge-tts` is installed). Output files are written
to the current directory.

| Script | What it shows |
| --- | --- |
| [`quickstart.py`](quickstart.py) | Text to MP3 in one line, plus `rate`, `volume` and `pitch`. Synchronous, no `asyncio` needed. |
| [`find_voice.py`](find_voice.py) | Listing voices, filtering them with `VoicesManager.find()`, and choosing one programmatically. |
| [`subtitles.py`](subtitles.py) | Using `stream()` to write audio and an SRT file from the same request, with sentence- or word-level cues. |
| [`play_while_streaming.py`](play_while_streaming.py) | Low-latency playback by piping chunks into `mpv` as they arrive. |
| [`batch.py`](batch.py) | Converting a long document into many files with bounded concurrency, retries and resumable output. |
| [`http_server.py`](http_server.py) | A small aiohttp server that streams generated speech to HTTP clients. |

## Things worth knowing

- **Sync or async.** `save()` and `stream()` are coroutines; `save_sync()` and
  `stream_sync()` wrap them for code without an event loop. Inside an async
  application, use the async versions.
- **One request per `Communicate`.** `stream()` can only be called once per
  object; create a new `Communicate` for each piece of text.
- **Long text is fine.** Text is split into service-sized chunks automatically,
  and subtitle offsets stay continuous across them.
- **Voice settings are validated early.** An invalid voice name, rate, volume or
  pitch raises `ValueError` from the constructor, before any network traffic.
- **Network failures** surface as `edge_tts.exceptions.EdgeTTSException`
  subclasses or `aiohttp` errors; `batch.py` shows one way to retry them.
- **Proxies and timeouts** are set with the `proxy`, `connect_timeout` and
  `receive_timeout` arguments to `Communicate`.
