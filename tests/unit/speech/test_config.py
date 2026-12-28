"""Tests for `onprem_jarvis.speech.config`."""

from __future__ import annotations

from pathlib import Path

import pytest

from onprem_jarvis.core.exceptions import ConfigError
from onprem_jarvis.speech.config import (
    DEFAULT_VOICE_MODELS_DIR,
    MIN_API_TOKEN_CHARS,
    SpeechConfig,
)


def test_config_with_empty_env_defaults_to_voice_models_under_home() -> None:
    config = SpeechConfig.from_env({})

    assert config.voice_models_dir == Path.home() / "voice_models"


def test_config_default_voice_models_dir_is_derived_from_home() -> None:
    """Derived, not written down, so the repo carries nobody's username."""
    assert Path.home() / "voice_models" == DEFAULT_VOICE_MODELS_DIR


def test_config_gpu_lock_path_is_the_existing_lock_beside_the_scripts() -> None:
    config = SpeechConfig.from_env({})

    assert config.gpu_lock_path == Path.home() / "voice_models" / ".gpu.lock"


def test_config_python_is_the_voice_models_virtualenv_interpreter() -> None:
    config = SpeechConfig.from_env({"SPEECH_VOICE_MODELS_DIR": "/srv/vm"})

    assert config.python == Path("/srv/vm/.venv/bin/python")


def test_config_with_empty_env_uses_documented_defaults() -> None:
    config = SpeechConfig.from_env({})

    assert (config.host, config.port) == ("127.0.0.1", 8090)
    assert config.default_voice == "Aiden"
    assert config.voices == ("Aiden", "Ryan")
    assert config.max_spoken_chars == 400


def test_config_reads_overrides_from_env() -> None:
    config = SpeechConfig.from_env(
        {
            "SPEECH_PORT": "9000",
            "TTS_VOICE": "Ryan",
            "MAX_SPOKEN_CHARS": "120",
            "SPEECH_STT_TIMEOUT_S": "30",
            "SPEECH_WORK_DIR": "/var/tmp/speech",
        }
    )

    assert config.port == 9000
    assert config.default_voice == "Ryan"
    assert config.max_spoken_chars == 120
    assert config.transcribe_timeout_s == 30.0
    assert config.work_dir == Path("/var/tmp/speech")


def test_config_with_non_numeric_port_raises_config_error_naming_the_variable() -> None:
    with pytest.raises(ConfigError, match="SPEECH_PORT"):
        SpeechConfig.from_env({"SPEECH_PORT": "eighty"})


def test_config_with_non_positive_timeout_raises_config_error() -> None:
    with pytest.raises(ConfigError, match="SPEECH_TTS_TIMEOUT_S"):
        SpeechConfig.from_env({"SPEECH_TTS_TIMEOUT_S": "0"})


def test_config_with_relative_voice_models_dir_raises_config_error() -> None:
    with pytest.raises(ConfigError, match="absolute"):
        SpeechConfig.from_env({"SPEECH_VOICE_MODELS_DIR": "voice_models"})


def test_config_with_default_voice_outside_allowed_voices_raises_config_error() -> None:
    with pytest.raises(ConfigError, match="TTS_VOICE"):
        SpeechConfig.from_env({"TTS_VOICE": "Vivian", "SPEECH_VOICES": "Aiden,Ryan"})


def test_config_with_empty_voice_list_raises_config_error() -> None:
    with pytest.raises(ConfigError, match="SPEECH_VOICES"):
        SpeechConfig.from_env({"SPEECH_VOICES": " , "})


def test_config_engine_defaults_to_resident() -> None:
    assert SpeechConfig.from_env({}).engine == "resident"


def test_config_engine_cold_is_the_script_per_request_fallback() -> None:
    assert SpeechConfig.from_env({"SPEECH_ENGINE": "cold"}).engine == "cold"


def test_config_engine_unknown_is_refused_naming_the_choices() -> None:
    with pytest.raises(ConfigError, match="resident"):
        SpeechConfig.from_env({"SPEECH_ENGINE": "warm"})


def test_config_worker_start_timeout_is_parsed() -> None:
    config = SpeechConfig.from_env({"SPEECH_WORKER_START_TIMEOUT_S": "90"})

    assert config.worker_start_timeout_s == 90.0


def test_from_env_api_token_defaults_to_none() -> None:
    assert SpeechConfig.from_env({}).api_token is None


def test_from_env_api_token_is_read_and_stripped() -> None:
    token = " " + "a" * 24 + " "

    assert SpeechConfig.from_env({"SPEECH_API_TOKEN": token}).api_token == "a" * 24


def test_from_env_blank_api_token_leaves_the_service_open() -> None:
    assert SpeechConfig.from_env({"SPEECH_API_TOKEN": "   "}).api_token is None


def test_from_env_placeholder_api_token_is_refused() -> None:
    with pytest.raises(ConfigError, match="SPEECH_API_TOKEN is still a placeholder"):
        SpeechConfig.from_env({"SPEECH_API_TOKEN": "changeme"})


def test_from_env_short_api_token_is_refused() -> None:
    with pytest.raises(ConfigError, match=f"shorter than {MIN_API_TOKEN_CHARS}"):
        SpeechConfig.from_env({"SPEECH_API_TOKEN": "a" * (MIN_API_TOKEN_CHARS - 1)})


def test_api_token_is_not_in_the_repr() -> None:
    token = "s3cret-" + "a" * 24

    assert token not in repr(SpeechConfig.from_env({"SPEECH_API_TOKEN": token}))


TOKEN = "a" * MIN_API_TOKEN_CHARS


@pytest.mark.parametrize("host", ["0.0.0.0", "100.64.0.3", "::", "gpu-host.tailnet.ts.net"])
def test_from_env_non_loopback_host_without_a_token_is_refused(host: str) -> None:
    """An unauthenticated service reachable from the network must not start."""
    with pytest.raises(ConfigError, match="SPEECH_API_TOKEN") as caught:
        SpeechConfig.from_env({"SPEECH_HOST": host})

    assert host in str(caught.value)


def test_from_env_non_loopback_host_with_a_token_is_accepted() -> None:
    config = SpeechConfig.from_env({"SPEECH_HOST": "0.0.0.0", "SPEECH_API_TOKEN": TOKEN})

    assert (config.host, config.api_token) == ("0.0.0.0", TOKEN)


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.53", "::1", "localhost", "LocalHost"])
def test_from_env_loopback_host_without_a_token_is_allowed(host: str) -> None:
    """Loopback is still its own authentication: nothing else can reach the port."""
    assert SpeechConfig.from_env({"SPEECH_HOST": host}).api_token is None
