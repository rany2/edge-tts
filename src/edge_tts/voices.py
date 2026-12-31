"""This module contains functions to list all available voices and a class to find the
correct voice based on their attributes."""

import json
import ssl
from typing import Any, Optional

import aiohttp
from typing_extensions import Self, Unpack

from .constants import SEC_MS_GEC_VERSION, VOICE_HEADERS, VOICE_LIST
from .drm import DRM
from .network import SSL_CTX
from .typing import Voice, VoicesManagerFind, VoicesManagerVoice


def _normalize_voice_tags(data: list[Voice]) -> list[Voice]:
    """Fill in missing voice tag fields with empty defaults.

    The voice list response normally carries a VoiceTag dict with
    ContentCategories and VoicePersonalities lists, but a null VoiceTag or
    null list fields would otherwise crash the fill-in below. Replace
    anything that is not a dict/list with the empty default and keep valid
    values untouched.
    """
    for voice in data:
        tag = voice.get("VoiceTag")
        if not isinstance(tag, dict):
            tag = {}
            voice["VoiceTag"] = tag
        if not isinstance(tag.get("ContentCategories"), list):
            tag["ContentCategories"] = []
        if not isinstance(tag.get("VoicePersonalities"), list):
            tag["VoicePersonalities"] = []
    return data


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

    return _normalize_voice_tags(data)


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
