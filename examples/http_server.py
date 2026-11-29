#!/usr/bin/env python3
"""Serve speech over HTTP, streaming audio to the client as it is generated.

    uv run examples/http_server.py
    curl "http://localhost:8080/speak?text=Hello+there" -o hello.mp3
    mpv "http://localhost:8080/speak?text=Hello+there&voice=en-GB-RyanNeural"

Uses aiohttp, which edge-tts already depends on. Because the response is
streamed, a browser <audio> element or mpv starts playing almost immediately.
"""

from aiohttp import web

import edge_tts

DEFAULT_VOICE = "en-US-AvaNeural"
MAX_CHARS = 5000


async def speak(request: web.Request) -> web.StreamResponse:
    text = request.query.get("text", "").strip()
    if not text:
        raise web.HTTPBadRequest(text="missing ?text=")
    if len(text) > MAX_CHARS:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_CHARS, actual_size=len(text))

    try:
        # Invalid voice, rate, volume or pitch values are rejected up front.
        communicate = edge_tts.Communicate(
            text,
            request.query.get("voice", DEFAULT_VOICE),
            rate=request.query.get("rate", "+0%"),
        )
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc

    response = web.StreamResponse(headers={"Content-Type": "audio/mpeg"})
    # Once headers are sent the status can no longer change, so a failure
    # past this point simply ends the response early.
    await response.prepare(request)
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            await response.write(chunk["data"])
    await response.write_eof()
    return response


def main() -> None:
    app = web.Application()
    app.router.add_get("/speak", speak)
    web.run_app(app, port=8080)


if __name__ == "__main__":
    main()
