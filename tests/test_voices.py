"""Tests for edge_tts.voices.VoicesManager (offline, using custom voices)."""

import asyncio
from collections.abc import Sequence

import pytest

from edge_tts.typing import Voice, VoicesManagerVoice
from edge_tts.voices import VoicesManager, _normalize_voice_tags


@pytest.fixture
def manager(sample_voices: list[Voice]) -> VoicesManager:
    return asyncio.run(VoicesManager.create(custom_voices=sample_voices))


def _short_names(voices: Sequence[VoicesManagerVoice]) -> list[str]:
    return sorted(v["ShortName"] for v in voices)


def test_language_is_derived_from_locale(manager: VoicesManager) -> None:
    assert {v["Language"] for v in manager.voices} == {"en", "fr"}


def test_find_by_single_attribute(manager: VoicesManager) -> None:
    assert _short_names(manager.find(Language="fr")) == ["fr-FR-HenriNeural"]


def test_find_by_multiple_attributes(manager: VoicesManager) -> None:
    assert _short_names(manager.find(Gender="Female", Language="en")) == [
        "en-GB-SoniaNeural",
        "en-US-EmmaMultilingualNeural",
    ]


def test_find_by_short_name(manager: VoicesManager) -> None:
    assert len(manager.find(ShortName="en-US-GuyNeural")) == 1


def test_find_no_match(manager: VoicesManager) -> None:
    assert manager.find(Locale="de-DE") == []


def test_find_without_filters_returns_all(manager: VoicesManager) -> None:
    assert len(manager.find()) == 4


def test_find_before_create_raises() -> None:
    with pytest.raises(RuntimeError):
        VoicesManager().find(Language="en")


def test_create_returns_calling_subclass(sample_voices: list[Voice]) -> None:
    class CustomVoicesManager(VoicesManager):
        pass

    manager = asyncio.run(CustomVoicesManager.create(custom_voices=sample_voices))
    assert isinstance(manager, CustomVoicesManager)


def test_normalize_voice_tags_fills_missing_and_null() -> None:
    voices = _normalize_voice_tags(
        [
            {"ShortName": "a"},  # type: ignore[list-item]
            {"ShortName": "b", "VoiceTag": None},  # type: ignore[list-item]
            {
                "ShortName": "c",
                "VoiceTag": {"ContentCategories": None, "VoicePersonalities": None},
            },  # type: ignore[list-item]
        ]
    )
    for voice in voices:
        assert voice["VoiceTag"] == {
            "ContentCategories": [],
            "VoicePersonalities": [],
        }


def test_normalize_voice_tags_keeps_valid_values() -> None:
    voices = _normalize_voice_tags(
        [
            {
                "ShortName": "a",
                "VoiceTag": {
                    "ContentCategories": ["News"],
                    "VoicePersonalities": ["Warm"],
                },
            }  # type: ignore[list-item]
        ]
    )
    assert voices[0]["VoiceTag"] == {
        "ContentCategories": ["News"],
        "VoicePersonalities": ["Warm"],
    }
