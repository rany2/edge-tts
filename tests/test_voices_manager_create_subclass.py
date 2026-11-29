import asyncio

from edge_tts.voices import VoicesManager

_VOICES = [
    {
        "Name": "Test Voice",
        "ShortName": "en-US-TestNeural",
        "Gender": "Female",
        "Locale": "en-US",
        "VoiceTag": {},
    }
]


def test_create_returns_calling_subclass():
    class CustomVoicesManager(VoicesManager):
        pass

    manager = asyncio.run(CustomVoicesManager.create(custom_voices=_VOICES))

    assert isinstance(manager, CustomVoicesManager)
    assert manager.find(Language="en") == manager.voices
