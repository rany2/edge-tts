"""Shared fixtures for the edge-tts test suite."""

from collections.abc import Iterator

import pytest

from edge_tts.drm import DRM
from edge_tts.typing import Voice


@pytest.fixture(autouse=True)
def _reset_clock_skew() -> Iterator[None]:
    """DRM keeps clock skew as class state; never let it leak between tests."""
    saved = DRM.clock_skew_seconds
    DRM.clock_skew_seconds = 0.0
    yield
    DRM.clock_skew_seconds = saved


def _voice(short_name: str, gender: str) -> Voice:
    locale = short_name.rsplit("-", 1)[0]
    return {
        "Name": f"Microsoft Server Speech Text to Speech Voice ({locale}, x)",
        "ShortName": short_name,
        "Gender": gender,  # type: ignore[typeddict-item]
        "Locale": locale,
        "SuggestedCodec": "audio-24khz-48kbitrate-mono-mp3",
        "FriendlyName": short_name,
        "Status": "GA",
        "VoiceTag": {"ContentCategories": [], "VoicePersonalities": []},
    }


@pytest.fixture
def sample_voices() -> list[Voice]:
    """A small offline stand-in for the service's voice list."""
    return [
        _voice("en-US-EmmaMultilingualNeural", "Female"),
        _voice("en-US-GuyNeural", "Male"),
        _voice("en-GB-SoniaNeural", "Female"),
        _voice("fr-FR-HenriNeural", "Male"),
    ]
