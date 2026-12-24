"""This module contains functions to list all available voices and a class to find the
correct voice based on their attributes."""

import difflib
import json
import re
import ssl
from typing import Any, Optional

import aiohttp
from typing_extensions import Self, Unpack

from .constants import SEC_MS_GEC_VERSION, VOICE_HEADERS, VOICE_LIST
from .drm import DRM
from .exceptions import UnknownVoice
from .network import SSL_CTX
from .typing import Voice, VoicesManagerFind, VoicesManagerVoice


async def __list_voices(
    session: aiohttp.ClientSession, ssl_ctx: ssl.SSLContext, proxy: Optional[str]
) -> list[Voice]:
    """
    Private function that makes the request to the voice list URL and parses the
    JSON response. This function is used by list_voices() and makes it easier to
    handle client response errors related to clock skew.

    Args:
        session (aiohttp.ClientSession): The aiohttp session to use for the request.
        ssl_ctx (ssl.SSLContext): The SSL context to use for the request.
        proxy (Optional[str]): The proxy to use for the request.

    Returns:
        List[Voice]: A list of voices and their attributes.
    """
    async with session.get(
        f"{VOICE_LIST}&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
        f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}",
        headers=DRM.headers_with_muid(VOICE_HEADERS),
        proxy=proxy,
        ssl=ssl_ctx,
        raise_for_status=True,
    ) as url:
        data: list[Any] = json.loads(await url.text())

    for voice in data:
        if "VoiceTag" not in voice:
            voice["VoiceTag"] = {}

        if "ContentCategories" not in voice["VoiceTag"]:
            voice["VoiceTag"]["ContentCategories"] = []

        if "VoicePersonalities" not in voice["VoiceTag"]:
            voice["VoiceTag"]["VoicePersonalities"] = []

    return data


async def list_voices(
    *, connector: Optional[aiohttp.BaseConnector] = None, proxy: Optional[str] = None
) -> list[Voice]:
    """
    List all available voices and their attributes.

    This pulls data from the URL used by Microsoft Edge to return a list of
    all available voices.

    Args:
        connector (Optional[aiohttp.BaseConnector]): The connector to use for the request.
            It is left open afterwards and the caller is responsible for closing it.
        proxy (Optional[str]): The proxy to use for the request.

    Returns:
        List[Voice]: A list of voices and their attributes.
    """
    async with aiohttp.ClientSession(
        connector=connector, connector_owner=connector is None, trust_env=True
    ) as session:
        try:
            data = await __list_voices(session, SSL_CTX, proxy)
        except aiohttp.ClientResponseError as e:
            if e.status != 403:
                raise

            DRM.handle_client_response_error(e)
            data = await __list_voices(session, SSL_CTX, proxy)
    return data


def _short_name(voice: str) -> str:
    """
    Turns a full service name back into the short name used in the voice list.

    Args:
        voice (str): A voice short name or full name.

    Returns:
        str: The short name, or the input unchanged if it is not a full name.
    """
    match = re.fullmatch(
        r"Microsoft Server Speech Text to Speech Voice \((.+), (.+)\)", voice
    )
    if match is None:
        return voice
    return f"{match.group(1)}-{match.group(2)}"


async def validate_voice(
    voice: str,
    *,
    connector: Optional[aiohttp.BaseConnector] = None,
    proxy: Optional[str] = None,
) -> Voice:
    """
    Check that a voice is in the service's voice list.

    The service does not always reject a voice it doesn't have: it can answer
    in a different voice without any error. Call this before synthesizing to
    catch a misspelled voice, or a voice the service no longer offers.

    Args:
        voice (str): A voice short name or full name, as passed to Communicate.
        connector (Optional[aiohttp.BaseConnector]): The connector to use for
            the request. It is left open afterwards and the caller is
            responsible for closing it.
        proxy (Optional[str]): The proxy to use for the request.

    Returns:
        Voice: The voice's entry in the service's voice list.

    Raises:
        UnknownVoice: If the voice is not in the service's voice list.
    """
    voices = await list_voices(connector=connector, proxy=proxy)
    short_name = _short_name(voice)
    short_names = [entry["ShortName"] for entry in voices]
    if short_name in short_names:
        return voices[short_names.index(short_name)]

    suggestions = difflib.get_close_matches(short_name, short_names, n=3, cutoff=0.85)
    if not suggestions:
        # Offer the voices for the same locale: they are the likely
        # replacements when the service drops a voice.
        suggestions = [
            entry["ShortName"]
            for entry in voices
            if short_name.startswith(f"{entry['Locale']}-")
        ][:3]
    hint = f" Closest names: {', '.join(suggestions)}." if suggestions else ""
    raise UnknownVoice(
        f"Voice '{short_name}' is not in the service's voice list. The service "
        "can reject it or speak in a different voice instead. See "
        f"list_voices() or --list-voices for the available voices.{hint}",
        voice=short_name,
        suggestions=tuple(suggestions),
    )


class VoicesManager:
    """
    A class to find the correct voice based on their attributes.
    """

    def __init__(self) -> None:
        self.voices: list[VoicesManagerVoice] = []
        self.called_create: bool = False

    @classmethod
    async def create(cls, custom_voices: Optional[list[Voice]] = None) -> Self:
        """
        Creates a VoicesManager object and populates it with all available voices.
        """
        self = cls()
        voices = await list_voices() if custom_voices is None else custom_voices
        self.voices = [
            {**voice, "Language": voice["Locale"].split("-")[0]} for voice in voices
        ]
        self.called_create = True
        return self

    def find(self, **kwargs: Unpack[VoicesManagerFind]) -> list[VoicesManagerVoice]:
        """
        Finds all matching voices based on the provided attributes.
        """
        if not self.called_create:
            raise RuntimeError(
                "VoicesManager.find() called before VoicesManager.create()"
            )

        matching_voices = [
            voice for voice in self.voices if kwargs.items() <= voice.items()
        ]
        return matching_voices
