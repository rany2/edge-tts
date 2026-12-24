# Troubleshooting

## `NoAudioReceived`: no audio came back

`edge_tts.exceptions.NoAudioReceived` means a request to the service ended without any audio. There are two different ways this happens, and the error message tells you which one you hit. Both are also available on the exception as `close_code` and `received` (the message types the service sent before the failure, such as `('response', 'turn.start')`).

### The service closed the connection before sending audio

```
ConnectionClosedBeforeAudio: The service closed the connection before sending any audio (close code 1006, received: response, turn.start). ...
```

The request was accepted, but the service dropped the connection, usually within a few seconds, before sending any audio ([#512](https://github.com/rany2/edge-tts/issues/512)). This is a problem on the service side, not with your parameters:

* **An overloaded voice.** Failures come in bursts and affect some voices more than others. The same request usually works again a few minutes later, or right away with a different voice.
* **Rate limiting or IP blocking.** Sustained bulk generation, and some home, datacenter, VPN or proxy addresses, get dropped much more often. If it fails from one network and works from another, this is the cause. Throttle your requests rather than retrying harder.

`Communicate` retries this case automatically: by default up to 2 more times, waiting 1 s and then 2 s. You can change this with `max_retries` and `retry_delay`:

```python
edge_tts.Communicate(text, voice, max_retries=4, retry_delay=2.0)
```

`ConnectionClosedBeforeAudio` is a subclass of `NoAudioReceived`, so existing code that catches `NoAudioReceived` still catches it. It's only raised once all retries have failed.

### The service finished the request without audio

```
NoAudioReceived: The service finished the request without sending any audio. ...
```

The service completed the request normally but had nothing to say. Retrying won't help, because it fails the same way every time:

* **The text.** The voice can't pronounce something in it, such as rare characters or a script the voice doesn't support. For example, the Cantonese voices return no audio for 摳 and 攢 ([#473](https://github.com/rany2/edge-tts/issues/473)). Narrow it down to the failing word.
* **The voice.** A voice listed by `edge-tts --list-voices` isn't guaranteed to work. If one voice always fails and another always works for the same text, the voice is the problem.

## The audio is in a different voice than the one requested

The service's voice list changes over time, and a voice can disappear from it. When the requested voice is not in the list, the service can answer in another voice without any error ([#559](https://github.com/rany2/edge-tts/issues/559)). `Communicate` cannot tell which voice the audio uses.

To catch this, check the voice before synthesizing. Pass `check_voice=True` to `Communicate`, use `--check-voice` in the command line, or call `validate_voice()` yourself. They raise `edge_tts.exceptions.UnknownVoice` when the voice is not in the current list. The exception lists the closest voice names in `suggestions`:

```python
import edge_tts
from edge_tts.exceptions import UnknownVoice

voice = "pt-BR-ThalitaMultilingualNeural"
try:
    edge_tts.Communicate("Olá!", voice, check_voice=True).save_sync("out.mp3")
except UnknownVoice as exc:
    print(exc, exc.suggestions)
```

## `IncompleteAudio`: the audio was cut off

```
IncompleteAudio: The service closed the connection before it finished sending the audio, so the audio is truncated ...
```

The service dropped the connection partway through. It has the same causes as `ConnectionClosedBeforeAudio`, but `Communicate` can't retry it on its own, because the audio received so far has already been passed to you. Earlier versions returned the truncated audio without any error.

Retry the whole request with a new `Communicate` (an instance can only be streamed once):

```python
import asyncio

import edge_tts
from edge_tts.exceptions import IncompleteAudio, NoAudioReceived


async def synthesize(
    text: str, voice: str, output_file: str, attempts: int = 3
) -> None:
    for attempt in range(1, attempts + 1):
        try:
            await edge_tts.Communicate(text, voice).save(output_file)
            return
        except (IncompleteAudio, NoAudioReceived):
            if attempt == attempts:
                raise
            await asyncio.sleep(2 ** (attempt - 1))
```

[`examples/batch.py`](examples/batch.py) shows retries combined with bounded concurrency for larger jobs.

If a listed voice keeps failing for the same text on more than one network, add your details to [#473](https://github.com/rany2/edge-tts/issues/473), including the full error message.
