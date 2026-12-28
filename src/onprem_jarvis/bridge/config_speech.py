"""The speech clients' settings: who hears and speaks for this bridge, and how.

Split from `config`, which builds the whole `BridgeConfig` and calls the
parsers here for `SPEECH_CLIENT` and the chosen client's own variables. Laid
out like `config_agents`, which does the same for `AGENT_BACKEND`
(docs/plans/completed/plan-open-source.md, slice 3).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal
from urllib.parse import urlsplit

from onprem_jarvis.bridge.config_values import HTTP_SCHEMES, required
from onprem_jarvis.core.env import is_placeholder
from onprem_jarvis.core.exceptions import ConfigError

#: The speech clients `SPEECH_CLIENT` may name.
SpeechKind = Literal["jarvis", "openai", "none"]
DEFAULT_SPEECH_CLIENT: Final[SpeechKind] = "jarvis"
_SPEECH_CLIENTS: Final[dict[str, SpeechKind]] = {
    "jarvis": "jarvis",
    "openai": "openai",
    "none": "none",
}
#: Default `SPEECH_OPENAI_MAX_SPOKEN_CHARS`. Matches this project's speech
#: service default (`MAX_SPOKEN_CHARS`), which applies the same cap itself.
DEFAULT_MAX_SPOKEN_CHARS: Final = 400
_MAX_SPOKEN_CHARS_LIMIT: Final = 64 * 1024
_ENDPOINT_SUFFIXES: Final = ("/audio/speech", "/audio/transcriptions")


@dataclass(frozen=True)
class OpenAISpeechSettings:
    """How to reach an OpenAI-compatible speech server (`SPEECH_CLIENT=openai`).

    Attributes:
        base_url: The API root, e.g. `http://127.0.0.1:8000/v1` for Speaches;
            `/audio/speech` and `/audio/transcriptions` are appended. No
            trailing slash.
        tts_model: The synthesis model the server serves, e.g.
            `speaches-ai/Kokoro-82M-v1.0-ONNX`.
        stt_model: The transcription model, e.g. `Systran/faster-whisper-small`.
        api_key: Bearer token; blank sends none. Excluded from `repr`.
        max_spoken_chars: Cap on the characters spoken from one reply. Such a
            server shapes nothing, so the bridge applies the cap itself.
    """

    base_url: str
    tts_model: str
    stt_model: str
    api_key: str = field(default="", repr=False)
    max_spoken_chars: int = DEFAULT_MAX_SPOKEN_CHARS


def speech_client(raw: str) -> SpeechKind:
    """The named speech client; unset means this project's own speech service."""
    kind = _SPEECH_CLIENTS.get(raw.strip().lower() or DEFAULT_SPEECH_CLIENT)
    if kind is None:
        raise ConfigError(
            f"SPEECH_CLIENT must be one of {', '.join(_SPEECH_CLIENTS)}; "
            "jarvis needs STT_URL and TTS_URL, openai the SPEECH_OPENAI_* settings, "
            "none needs neither and speaks nothing."
        )
    return kind


def openai_speech_settings(env: Mapping[str, str]) -> OpenAISpeechSettings:
    """The speech server's settings, required when `SPEECH_CLIENT=openai`."""
    return OpenAISpeechSettings(
        base_url=_base_url(required(env, "SPEECH_OPENAI_BASE_URL")),
        tts_model=required(env, "SPEECH_OPENAI_TTS_MODEL"),
        stt_model=required(env, "SPEECH_OPENAI_STT_MODEL"),
        api_key=_api_key(env.get("SPEECH_OPENAI_API_KEY", "")),
        max_spoken_chars=_max_spoken_chars(env.get("SPEECH_OPENAI_MAX_SPOKEN_CHARS", "")),
    )


def _base_url(raw: str) -> str:
    """The API root an OpenAI-compatible speech server serves its routes under."""
    base_url = raw.rstrip("/")
    parts = urlsplit(base_url)
    if parts.scheme not in HTTP_SCHEMES or not parts.netloc:
        raise ConfigError(
            "SPEECH_OPENAI_BASE_URL must be an absolute http(s):// URL to the API root, "
            "e.g. http://127.0.0.1:8000/v1 for Speaches."
        )
    if base_url.endswith(_ENDPOINT_SUFFIXES):
        raise ConfigError(
            "SPEECH_OPENAI_BASE_URL is the API root, not the endpoint: drop /audio/speech "
            "and /audio/transcriptions, e.g. http://127.0.0.1:8000/v1."
        )
    return base_url


def _api_key(raw: str) -> str:
    """An optional bearer token for the speech server; never a placeholder."""
    api_key = raw.strip()
    if api_key and is_placeholder(api_key):
        raise ConfigError(
            "SPEECH_OPENAI_API_KEY is still a placeholder. Set the server's real key, or "
            "remove SPEECH_OPENAI_API_KEY for a local server that needs none."
        )
    return api_key


def _max_spoken_chars(raw: str) -> int:
    """`SPEECH_OPENAI_MAX_SPOKEN_CHARS`: unset means the default; never zero."""
    raw = raw.strip()
    if not raw:
        return DEFAULT_MAX_SPOKEN_CHARS
    if not raw.isdigit() or not 0 < int(raw) <= _MAX_SPOKEN_CHARS_LIMIT:
        raise ConfigError(
            f"SPEECH_OPENAI_MAX_SPOKEN_CHARS must be a whole number from 1 to "
            f"{_MAX_SPOKEN_CHARS_LIMIT}: how much of a reply is spoken aloud."
        )
    return int(raw)
