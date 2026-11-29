# Troubleshooting

## `NoAudioReceived`: "No audio was received"

`edge_tts.exceptions.NoAudioReceived` is raised when the session with the service completes without any audio being sent back. The connection itself succeeded, so the problem is in what was requested or in how the service handled it, not in the transport.

Common causes, reported in [#473](https://github.com/rany2/edge-tts/issues/473), roughly from most to least frequent:

* **Upstream service state.** The service sometimes ends a request without audio and then succeeds a minute later. This is intermittent, and a retry usually clears it.
* **The voice.** Some voices fail consistently while others work. Being listed by `edge-tts --list-voices` doesn't guarantee the service will synthesize with it. If one voice always fails and another always works for the same text, the voice is the problem.
* **The text.** Text the voice can't pronounce, such as rare characters or unusual scripts, can also produce no audio. Narrow it down to the failing word.
* **Region, IP or proxy.** Datacenter, VPN and proxied connections, and some regions, are served less reliably. Compare with and without `--proxy`.
* **Bulk generation.** Sustained high request rates produce more of these failures. Throttle rather than retrying harder.

### Retrying

A retry helps only with the first cause. It won't fix a voice or text the service refuses, so keep the attempt count small and let persistent failures surface. Each attempt needs a new `Communicate`, because an instance can only be streamed once.

```python
import asyncio

import edge_tts
from edge_tts.exceptions import NoAudioReceived


async def synthesize(
    text: str, voice: str, output_file: str, attempts: int = 3
) -> None:
    for attempt in range(1, attempts + 1):
        try:
            await edge_tts.Communicate(text, voice).save(output_file)
            return
        except NoAudioReceived:
            if attempt == attempts:
                raise
            await asyncio.sleep(2 ** (attempt - 1))
```

[`examples/batch.py`](examples/batch.py) shows retries combined with bounded concurrency for larger jobs.

If every attempt fails for the same voice and text, try a different voice, shorter text or a different network. If it keeps reproducing with a listed voice, add your details to [#473](https://github.com/rany2/edge-tts/issues/473).
