"""Tests for edge_tts.voices.VoicesManager (offline, using custom voices)."""

import asyncio
from collections.abc import Sequence
from unittest import mock

import pytest

from edge_tts.exceptions import UnknownVoice
from edge_tts.typing import Voice, VoicesManagerVoice
from edge_tts.voices import VoicesManager, validate_voice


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


class TestValidateVoice:
    def _validate(
        self, voice: str, sample_voices: list[Voice], **kwargs: object
    ) -> Voice:
        with mock.patch(
            "edge_tts.voices.list_voices", return_value=sample_voices
        ) as list_mock:
            entry = asyncio.run(validate_voice(voice, **kwargs))  # type: ignore[arg-type]
        self.list_mock = list_mock
        return entry

    def test_accepts_short_name(self, sample_voices: list[Voice]) -> None:
        entry = self._validate("en-US-GuyNeural", sample_voices)
        assert entry["ShortName"] == "en-US-GuyNeural"
        self.list_mock.assert_awaited_once_with(connector=None, proxy=None)

    def test_accepts_full_name(self, sample_voices: list[Voice]) -> None:
        entry = self._validate(
            "Microsoft Server Speech Text to Speech Voice (en-US, GuyNeural)",
            sample_voices,
        )
        assert entry["ShortName"] == "en-US-GuyNeural"

    def test_passes_connector_and_proxy(self, sample_voices: list[Voice]) -> None:
        connector = mock.MagicMock()
        self._validate(
            "en-US-GuyNeural",
            sample_voices,
            connector=connector,
            proxy="http://proxy.example:8080",
        )
        self.list_mock.assert_awaited_once_with(
            connector=connector, proxy="http://proxy.example:8080"
        )

    def test_rejects_unknown_voice(self, sample_voices: list[Voice]) -> None:
        with pytest.raises(UnknownVoice) as exc_info:
            self._validate("pt-BR-ThalitaMultilingualNeural", sample_voices)
        assert exc_info.value.voice == "pt-BR-ThalitaMultilingualNeural"
        assert "pt-BR-ThalitaMultilingualNeural" in str(exc_info.value)

    def test_suggests_close_names(self, sample_voices: list[Voice]) -> None:
        with pytest.raises(UnknownVoice) as exc_info:
            self._validate("en-US-GuyNeura", sample_voices)
        assert exc_info.value.suggestions == ("en-US-GuyNeural",)
        assert "en-US-GuyNeural" in str(exc_info.value)

    def test_no_suggestions_for_unrelated_name(
        self, sample_voices: list[Voice]
    ) -> None:
        with pytest.raises(UnknownVoice) as exc_info:
            self._validate("zz-ZZ-ZzzNeural", sample_voices)
        assert exc_info.value.suggestions == ()
        assert "Closest names" not in str(exc_info.value)

    def test_suggests_voices_for_the_same_locale(
        self, sample_voices: list[Voice]
    ) -> None:
        with pytest.raises(UnknownVoice) as exc_info:
            self._validate("fr-FR-GoneNeural", sample_voices)
        assert exc_info.value.suggestions == ("fr-FR-HenriNeural",)
