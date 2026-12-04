"""Tests for edge_tts.config."""

import pytest

from edge_tts.config import TTSConfig

LONG_PREFIX = "Microsoft Server Speech Text to Speech Voice"


def _config(**overrides: object) -> TTSConfig:
    kwargs: dict[str, object] = {
        "voice": "en-US-EmmaMultilingualNeural",
        "rate": "+0%",
        "volume": "+0%",
        "pitch": "+0Hz",
        "boundary": "SentenceBoundary",
    }
    kwargs.update(overrides)
    return TTSConfig(**kwargs)  # type: ignore[arg-type]


class TestVoiceNormalization:
    @pytest.mark.parametrize(
        "short, expected",
        [
            ("en-US-EmmaMultilingualNeural", "(en-US, EmmaMultilingualNeural)"),
            ("fil-PH-AngeloNeural", "(fil-PH, AngeloNeural)"),
            ("zh-CN-liaoning-XiaobeiNeural", "(zh-CN-liaoning, XiaobeiNeural)"),
            ("iu-Latn-CA-TaqqiqNeural", "(iu-Latn-CA, TaqqiqNeural)"),
            ("iu-Cans-CA-SiqiniqNeural", "(iu-Cans-CA, SiqiniqNeural)"),
        ],
    )
    def test_short_name_is_expanded(self, short: str, expected: str) -> None:
        assert _config(voice=short).voice == f"{LONG_PREFIX} {expected}"

    def test_long_name_is_kept(self) -> None:
        long_name = f"{LONG_PREFIX} (cy-GB, NiaNeural)"
        assert _config(voice=long_name).voice == long_name

    def test_invalid_voice_rejected(self) -> None:
        with pytest.raises(ValueError):
            _config(voice="not a voice")

    def test_non_str_voice_rejected(self) -> None:
        with pytest.raises(TypeError):
            _config(voice=123)


class TestProsodyValidation:
    @pytest.mark.parametrize(
        "field, value",
        [("rate", "+10%"), ("rate", "-50%"), ("volume", "+0%"), ("pitch", "-5Hz")],
    )
    def test_valid_values_accepted(self, field: str, value: str) -> None:
        assert getattr(_config(**{field: value}), field) == value

    @pytest.mark.parametrize(
        "field, value",
        [
            ("rate", "10%"),
            ("rate", "+10"),
            ("volume", "+1.5%"),
            ("pitch", "+5%"),
            ("pitch", "5Hz"),
        ],
    )
    def test_invalid_values_rejected(self, field: str, value: str) -> None:
        with pytest.raises(ValueError, match=field):
            _config(**{field: value})

    def test_non_str_rejected(self) -> None:
        with pytest.raises(TypeError):
            _config(rate=10)

    @pytest.mark.parametrize(
        "field, value",
        [("rate", "+10%\n"), ("volume", "-20%\n"), ("pitch", "+5Hz\n")],
    )
    def test_trailing_newline_rejected(self, field: str, value: str) -> None:
        with pytest.raises(ValueError, match=field):
            _config(**{field: value})

    def test_voice_trailing_newline_rejected(self) -> None:
        with pytest.raises(ValueError, match="voice"):
            _config(
                voice="Microsoft Server Speech Text to Speech Voice (en-US, GuyNeural)\n"
            )


class TestBoundaryValidation:
    @pytest.mark.parametrize("boundary", ["WordBoundary", "SentenceBoundary"])
    def test_valid_values_accepted(self, boundary: str) -> None:
        assert _config(boundary=boundary).boundary == boundary

    @pytest.mark.parametrize(
        "boundary",
        ["", "word", "Word", "Sentence", "WordBoundary\n", "SentenceBoundary "],
    )
    def test_invalid_values_rejected(self, boundary: str) -> None:
        with pytest.raises(ValueError, match="boundary"):
            _config(boundary=boundary)

    @pytest.mark.parametrize("boundary", [None, 123, True])
    def test_non_str_rejected(self, boundary: object) -> None:
        with pytest.raises(TypeError, match="boundary"):
            _config(boundary=boundary)
