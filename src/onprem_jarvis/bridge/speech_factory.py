"""Builds the speech client `SPEECH_CLIENT` names, from the config.

Split from `app`, the composition root, as `agent_factory` is. A new speech
client is one factory here and one entry in `SPEECH_FACTORIES`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Final

import httpx

from onprem_jarvis.bridge.config import BridgeConfig
from onprem_jarvis.bridge.config_speech import SpeechKind
from onprem_jarvis.bridge.speech import SpeechBackend
from onprem_jarvis.bridge.speech_client import SpeechClient
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.speech_none import NoSpeech
from onprem_jarvis.bridge.speech_openai import OpenAISpeechClient
from onprem_jarvis.core.exceptions import ConfigError
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

#: Builds one speech client from the config.
SpeechFactory = Callable[[BridgeConfig, httpx.AsyncClient], SpeechBackend]


def _jarvis_speech(config: BridgeConfig, http: httpx.AsyncClient) -> SpeechBackend:
    transport = SpeechHttp(
        http, client_name=config.speech_client_name, api_token=config.speech_api_token
    )
    return SpeechClient(
        transport, stt_url=config.stt_url, tts_url=config.tts_url, voice=config.tts_voice
    )


def _openai_speech(config: BridgeConfig, http: httpx.AsyncClient) -> SpeechBackend:
    settings = config.speech_openai
    if settings is None:
        raise ConfigError("SPEECH_CLIENT=openai needs the SPEECH_OPENAI_* settings.")
    transport = SpeechHttp(http, client_name=config.speech_client_name, api_token=settings.api_key)
    return OpenAISpeechClient(transport, settings, voice=config.tts_voice)


def _no_speech(_config: BridgeConfig, _http: httpx.AsyncClient) -> SpeechBackend:
    return NoSpeech()


#: Builds the client `SPEECH_CLIENT` names. A new client is one entry here.
SPEECH_FACTORIES: Final[Mapping[SpeechKind, SpeechFactory]] = {
    "jarvis": _jarvis_speech,
    "openai": _openai_speech,
    "none": _no_speech,
}


def build_speech(config: BridgeConfig, http: httpx.AsyncClient) -> SpeechBackend:
    """The speech client `config.speech_client` names.

    Args:
        config: The bridge's configuration.
        http: Shared async HTTP client; the caller owns its lifecycle.

    Returns:
        The client, which declares what this bridge can hear and say.

    Raises:
        ConfigError: The chosen client's settings are missing.
    """
    speech = SPEECH_FACTORIES[config.speech_client](config, http)
    logger.info(
        "bridge.speech.client.chosen",
        extra=log_fields(
            client=config.speech_client,
            transcription=speech.capabilities.transcription,
            synthesis=speech.capabilities.synthesis,
        ),
    )
    return speech
