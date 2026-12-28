"""`SPEECH_CLIENT` picks the speech client the bridge runs with."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from onprem_jarvis.bridge.config import BridgeConfig
from onprem_jarvis.bridge.config_speech import OpenAISpeechSettings, SpeechKind
from onprem_jarvis.bridge.speech_client import SpeechClient
from onprem_jarvis.bridge.speech_factory import build_speech
from onprem_jarvis.bridge.speech_none import NoSpeech
from onprem_jarvis.bridge.speech_openai import OpenAISpeechClient
from onprem_jarvis.core.exceptions import ConfigError

SPEECH_OPENAI = OpenAISpeechSettings(
    base_url="http://speech.test/v1", tts_model="kokoro", stt_model="whisper-small"
)


def config(tmp_path: Path, **overrides: object) -> BridgeConfig:
    base = BridgeConfig(
        port=8080,
        session_key="echo",
        agent_backend="echo",
        stt_url="http://speech.test/v1/audio/transcriptions",
        tts_url="http://speech.test/v1/audio/speech",
        tts_voice="Aiden",
        voice_brief_prompt="",
        web_root=tmp_path,
        allowed_users=frozenset({"me@example.com"}),
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


@pytest.fixture
def http() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))


def test_jarvis_is_the_default_and_builds_this_project_s_speech_client(
    tmp_path: Path, http: httpx.AsyncClient
) -> None:
    speech = build_speech(config(tmp_path), http)

    assert isinstance(speech, SpeechClient)
    assert speech.capabilities.transcription and speech.capabilities.synthesis


def test_openai_builds_the_openai_compatible_client(
    tmp_path: Path, http: httpx.AsyncClient
) -> None:
    settings = config(tmp_path, speech_client="openai", speech_openai=SPEECH_OPENAI)

    assert isinstance(build_speech(settings, http), OpenAISpeechClient)


def test_none_builds_a_client_that_neither_hears_nor_speaks(
    tmp_path: Path, http: httpx.AsyncClient
) -> None:
    speech = build_speech(config(tmp_path, speech_client="none"), http)

    assert isinstance(speech, NoSpeech)
    assert not speech.capabilities.transcription and not speech.capabilities.synthesis


@pytest.mark.parametrize("client", ["jarvis", "openai", "none"])
def test_the_chosen_client_and_its_capabilities_are_logged(
    tmp_path: Path, http: httpx.AsyncClient, logs: pytest.LogCaptureFixture, client: SpeechKind
) -> None:
    openai = SPEECH_OPENAI if client == "openai" else None

    build_speech(config(tmp_path, speech_client=client, speech_openai=openai), http)

    [chosen] = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.speech.client.chosen"]
    assert chosen["client"] == client


def test_an_openai_config_without_its_settings_is_refused(
    tmp_path: Path, http: httpx.AsyncClient
) -> None:
    """`BridgeConfig` refuses this pairing too; the factory never trusts that."""
    settings = config(tmp_path, speech_client="openai", speech_openai=SPEECH_OPENAI)
    object.__setattr__(settings, "speech_openai", None)

    with pytest.raises(ConfigError, match="SPEECH_OPENAI_"):
        build_speech(settings, http)
