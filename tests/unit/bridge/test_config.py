"""Tests for bridge configuration loading."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from onprem_jarvis.bridge.attachment_limits import AttachmentLimits
from onprem_jarvis.bridge.config import DEFAULT_BRIEF_PROMPT, BridgeConfig, load_config
from onprem_jarvis.bridge.config_agents import (
    DEFAULT_HISTORY_TURNS,
    DEFAULT_SYSTEM_PROMPT,
    AgentKind,
    OpenAISettings,
    OpenClawSettings,
)
from onprem_jarvis.bridge.config_speech import (
    DEFAULT_MAX_SPOKEN_CHARS,
    OpenAISpeechSettings,
    SpeechKind,
)
from onprem_jarvis.bridge.trust import TrustedProxy
from onprem_jarvis.core.exceptions import ConfigError

VALID_ENV = {
    "BRIDGE_PORT": "8080",
    "OPENCLAW_GATEWAY_URL": "http://127.0.0.1:18789",
    "OPENCLAW_GATEWAY_TOKEN": "tok-abcdef123456",
    "OPENCLAW_SESSION_KEY": "agent:main:voice",
    "STT_URL": "http://127.0.0.1:8090/v1/audio/transcriptions",
    "TTS_URL": "http://127.0.0.1:8090/v1/audio/speech",
    "BRIDGE_ALLOWED_USERS": "me@example.com",
}


def test_load_config_valid_env_returns_typed_config(tmp_path: Path) -> None:
    config = load_config(VALID_ENV, web_root=tmp_path)

    assert config == BridgeConfig(
        port=8080,
        openclaw=OpenClawSettings(
            gateway_url="ws://127.0.0.1:18789", gateway_token="tok-abcdef123456"
        ),
        session_key="agent:main:voice",
        voice_brief_prompt=DEFAULT_BRIEF_PROMPT,
        stt_url="http://127.0.0.1:8090/v1/audio/transcriptions",
        tts_url="http://127.0.0.1:8090/v1/audio/speech",
        tts_voice="Aiden",
        web_root=tmp_path,
        allowed_users=frozenset({"me@example.com"}),
    )


def test_load_config_state_dir_is_optional(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).state_dir is None
    assert load_config({**VALID_ENV, "BRIDGE_STATE_DIR": " "}, web_root=tmp_path).state_dir is None


def test_load_config_state_dir_set_is_a_path(tmp_path: Path) -> None:
    config = load_config(
        {**VALID_ENV, "BRIDGE_STATE_DIR": "/var/lib/onprem-jarvis-bridge"}, web_root=tmp_path
    )

    assert config.state_dir == Path("/var/lib/onprem-jarvis-bridge")


def test_load_config_file_roots_default_to_none(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).file_roots == ()


def test_load_config_file_roots_are_absolute_normalized_and_unique(tmp_path: Path) -> None:
    env = {**VALID_ENV, "BRIDGE_FILE_ROOTS": " /data/repos/ , /data/vault,/data/repos"}

    roots = load_config(env, web_root=tmp_path).file_roots

    assert roots == (Path("/data/repos"), Path("/data/vault"))


def test_load_config_relative_file_root_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_FILE_ROOTS"):
        load_config({**VALID_ENV, "BRIDGE_FILE_ROOTS": "repos"}, web_root=tmp_path)


def test_load_config_tts_voice_set_overrides_default(tmp_path: Path) -> None:
    config = load_config({**VALID_ENV, "TTS_VOICE": "Ryan"}, web_root=tmp_path)

    assert config.tts_voice == "Ryan"


@pytest.mark.parametrize(
    ("http_url", "ws_url"),
    [
        ("http://127.0.0.1:18789", "ws://127.0.0.1:18789"),
        ("https://gw.example:443/base", "wss://gw.example:443/base"),
        ("ws://127.0.0.1:18789", "ws://127.0.0.1:18789"),
    ],
)
def test_load_config_gateway_url_is_normalized_to_websocket(
    tmp_path: Path, http_url: str, ws_url: str
) -> None:
    config = load_config({**VALID_ENV, "OPENCLAW_GATEWAY_URL": http_url}, web_root=tmp_path)

    assert config.openclaw is not None
    assert config.openclaw.gateway_url == ws_url


@pytest.mark.parametrize("missing", sorted(VALID_ENV))
def test_load_config_missing_required_value_raises_naming_it(tmp_path: Path, missing: str) -> None:
    env = {k: v for k, v in VALID_ENV.items() if k != missing}

    with pytest.raises(ConfigError, match=missing):
        load_config(env, web_root=tmp_path)


def test_load_config_blank_value_counts_as_missing(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="OPENCLAW_SESSION_KEY"):
        load_config({**VALID_ENV, "OPENCLAW_SESSION_KEY": "  "}, web_root=tmp_path)


@pytest.mark.parametrize("port", ["eighty", "0", "70000"])
def test_load_config_bad_port_raises(tmp_path: Path, port: str) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_PORT"):
        load_config({**VALID_ENV, "BRIDGE_PORT": port}, web_root=tmp_path)


@pytest.mark.parametrize("key", ["OPENCLAW_GATEWAY_URL", "STT_URL", "TTS_URL"])
def test_load_config_url_without_scheme_raises(tmp_path: Path, key: str) -> None:
    with pytest.raises(ConfigError, match=key):
        load_config({**VALID_ENV, key: "127.0.0.1:8090"}, web_root=tmp_path)


@pytest.mark.parametrize("placeholder", ["changeme", "<gateway token>", "CHANGE_ME"])
def test_load_config_placeholder_token_raises(tmp_path: Path, placeholder: str) -> None:
    with pytest.raises(ConfigError, match="OPENCLAW_GATEWAY_TOKEN"):
        load_config({**VALID_ENV, "OPENCLAW_GATEWAY_TOKEN": placeholder}, web_root=tmp_path)


def test_load_config_missing_web_root_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="web root"):
        load_config(VALID_ENV, web_root=tmp_path / "absent")


def test_load_config_error_never_contains_token(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        load_config({**VALID_ENV, "BRIDGE_PORT": "x"}, web_root=tmp_path)

    assert "tok-abcdef123456" not in str(caught.value)


def test_config_repr_hides_token(tmp_path: Path) -> None:
    config = load_config(VALID_ENV, web_root=tmp_path)

    assert "tok-abcdef123456" not in repr(config)


def test_load_config_no_voice_brief_prompt_uses_the_default(tmp_path: Path) -> None:
    config = load_config(VALID_ENV, web_root=tmp_path)
    assert config.voice_brief_prompt == DEFAULT_BRIEF_PROMPT


def test_load_config_voice_brief_prompt_overrides_the_default(tmp_path: Path) -> None:
    env = {**VALID_ENV, "VOICE_BRIEF_PROMPT": "Two words max."}
    config = load_config(env, web_root=tmp_path)
    assert config.voice_brief_prompt == "Two words max."


def test_load_config_blank_voice_brief_prompt_disables_prefixing(tmp_path: Path) -> None:
    env = {**VALID_ENV, "VOICE_BRIEF_PROMPT": "   "}
    config = load_config(env, web_root=tmp_path)
    assert config.voice_brief_prompt == ""


def test_load_config_allowed_users_are_split_trimmed_and_casefolded(tmp_path: Path) -> None:
    env = {**VALID_ENV, "BRIDGE_ALLOWED_USERS": " Me@Example.com, you@example.com ,, "}

    config = load_config(env, web_root=tmp_path)

    assert config.allowed_users == frozenset({"me@example.com", "you@example.com"})


def test_load_config_allowed_users_of_only_separators_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_ALLOWED_USERS"):
        load_config({**VALID_ENV, "BRIDGE_ALLOWED_USERS": " , ,"}, web_root=tmp_path)


def test_load_config_allowed_origins_default_to_none(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).allowed_origins == frozenset()


def test_load_config_allowed_origins_are_read(tmp_path: Path) -> None:
    env = {**VALID_ENV, "BRIDGE_ALLOWED_ORIGINS": "app://obsidian.md, capacitor://localhost"}

    config = load_config(env, web_root=tmp_path)

    assert config.allowed_origins == frozenset({"app://obsidian.md", "capacitor://localhost"})


def test_load_config_trusts_no_front_end_unless_one_is_named(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).trust_proxy is TrustedProxy.NONE


def test_load_config_reads_the_trusted_front_end(tmp_path: Path) -> None:
    env = {**VALID_ENV, "BRIDGE_TRUST_PROXY": "tailscale"}

    assert load_config(env, web_root=tmp_path).trust_proxy is TrustedProxy.TAILSCALE


def test_load_config_refuses_a_front_end_it_cannot_trust(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_TRUST_PROXY"):
        load_config({**VALID_ENV, "BRIDGE_TRUST_PROXY": "nginx"}, web_root=tmp_path)


def test_load_config_speech_api_token_defaults_to_blank(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).speech_api_token == ""


def test_load_config_speech_api_token_is_read_and_stripped(tmp_path: Path) -> None:
    env = {**VALID_ENV, "SPEECH_API_TOKEN": "  speech-tok-abcdef123456  "}

    assert load_config(env, web_root=tmp_path).speech_api_token == "speech-tok-abcdef123456"


def test_load_config_placeholder_speech_api_token_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="SPEECH_API_TOKEN is still a placeholder"):
        load_config({**VALID_ENV, "SPEECH_API_TOKEN": "changeme"}, web_root=tmp_path)


def test_speech_api_token_is_not_in_the_repr(tmp_path: Path) -> None:
    env = {**VALID_ENV, "SPEECH_API_TOKEN": "speech-tok-abcdef123456"}

    assert "speech-tok" not in repr(load_config(env, web_root=tmp_path))


def test_load_config_speech_client_name_defaults_to_bridge(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).speech_client_name == "bridge"


def test_load_config_speech_client_name_is_read(tmp_path: Path) -> None:
    env = {**VALID_ENV, "SPEECH_CLIENT_NAME": " pi "}

    assert load_config(env, web_root=tmp_path).speech_client_name == "pi"


@pytest.mark.parametrize("name", ["relay host", "pi\nstatus", "x" * 33, "pi:8080"])
def test_load_config_unloggable_speech_client_name_is_refused(name: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="SPEECH_CLIENT_NAME must be"):
        load_config({**VALID_ENV, "SPEECH_CLIENT_NAME": name}, web_root=tmp_path)


def test_load_config_bridge_name_defaults_to_jarvis(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).name == "Jarvis"


def test_load_config_bridge_name_is_the_machines_name(tmp_path: Path) -> None:
    config = load_config({**VALID_ENV, "BRIDGE_NAME": "  Relay-Host "}, web_root=tmp_path)

    assert config.name == "Relay-Host"


def test_load_config_bridge_name_too_long_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_NAME"):
        load_config({**VALID_ENV, "BRIDGE_NAME": "x" * 41}, web_root=tmp_path)


def test_load_config_agent_backend_defaults_to_openclaw(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).agent_backend == "openclaw"


def test_load_config_echo_backend_needs_no_openclaw_settings(tmp_path: Path) -> None:
    env = {k: v for k, v in VALID_ENV.items() if not k.startswith("OPENCLAW_")}

    config = load_config({**env, "AGENT_BACKEND": " Echo "}, web_root=tmp_path)

    assert config.agent_backend == "echo"
    assert config.openclaw is None
    assert config.session_key == "echo"


def test_load_config_echo_backend_ignores_openclaw_settings(tmp_path: Path) -> None:
    config = load_config({**VALID_ENV, "AGENT_BACKEND": "echo"}, web_root=tmp_path)

    assert config.openclaw is None
    assert config.session_key == "echo"


def test_load_config_unknown_agent_backend_is_refused_naming_the_choices(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="AGENT_BACKEND must be one of openclaw, echo"):
        load_config({**VALID_ENV, "AGENT_BACKEND": "telepathy"}, web_root=tmp_path)


@pytest.mark.parametrize(
    ("backend", "openclaw"),
    [("openclaw", None), ("echo", OpenClawSettings(gateway_url="ws://gw", gateway_token="t"))],
)
def test_bridge_config_refuses_openclaw_settings_that_do_not_match_the_backend(
    tmp_path: Path, backend: AgentKind, openclaw: OpenClawSettings | None
) -> None:
    with pytest.raises(ConfigError, match="exactly when"):
        replace(load_config(VALID_ENV, web_root=tmp_path), agent_backend=backend, openclaw=openclaw)


OPENAI_ENV = {
    **{k: v for k, v in VALID_ENV.items() if not k.startswith("OPENCLAW_")},
    "AGENT_BACKEND": "openai",
    "OPENAI_BASE_URL": "http://127.0.0.1:11434/v1/",
    "OPENAI_MODEL": "qwen2.5:7b",
}


def test_load_config_openai_backend_reads_the_chat_server_settings(tmp_path: Path) -> None:
    config = load_config(OPENAI_ENV, web_root=tmp_path)

    assert config.agent_backend == "openai"
    assert config.openclaw is None
    assert config.session_key == "openai"
    assert config.openai == OpenAISettings(
        base_url="http://127.0.0.1:11434/v1",
        model="qwen2.5:7b",
        api_key="",
        system_prompt=DEFAULT_SYSTEM_PROMPT,
        history_turns=DEFAULT_HISTORY_TURNS,
    )


def test_load_config_openai_optional_settings(tmp_path: Path) -> None:
    env = {
        **OPENAI_ENV,
        "OPENAI_API_KEY": " sk-real-key ",
        "OPENAI_SYSTEM_PROMPT": "  You are {name}.  ",
        "OPENAI_HISTORY_TURNS": "0",
    }

    settings = load_config(env, web_root=tmp_path).openai

    assert settings is not None
    assert (settings.api_key, settings.system_prompt, settings.history_turns) == (
        "sk-real-key",
        "You are {name}.",
        0,
    )


def test_load_config_openai_blank_system_prompt_means_none(tmp_path: Path) -> None:
    settings = load_config({**OPENAI_ENV, "OPENAI_SYSTEM_PROMPT": ""}, web_root=tmp_path).openai

    assert settings is not None and settings.system_prompt == ""


def test_load_config_openai_key_is_kept_out_of_repr(tmp_path: Path) -> None:
    config = load_config({**OPENAI_ENV, "OPENAI_API_KEY": "sk-secret-123"}, web_root=tmp_path)

    assert "sk-secret-123" not in repr(config)


@pytest.mark.parametrize(
    ("overrides", "names"),
    [
        ({"OPENAI_BASE_URL": ""}, "OPENAI_BASE_URL is not set"),
        ({"OPENAI_MODEL": " "}, "OPENAI_MODEL is not set"),
        ({"OPENAI_BASE_URL": "127.0.0.1:11434/v1"}, "OPENAI_BASE_URL must be an absolute"),
        ({"OPENAI_BASE_URL": "http://h/v1/chat/completions"}, "drop /chat/completions"),
        ({"OPENAI_API_KEY": "changeme"}, "OPENAI_API_KEY is still a placeholder"),
        ({"OPENAI_HISTORY_TURNS": "-1"}, "OPENAI_HISTORY_TURNS"),
        ({"OPENAI_HISTORY_TURNS": "201"}, "OPENAI_HISTORY_TURNS"),
    ],
)
def test_load_config_openai_refuses_bad_settings_naming_them(
    tmp_path: Path, overrides: dict[str, str], names: str
) -> None:
    with pytest.raises(ConfigError, match=names):
        load_config({**OPENAI_ENV, **overrides}, web_root=tmp_path)


def test_bridge_config_refuses_openai_settings_that_do_not_match_the_backend(
    tmp_path: Path,
) -> None:
    openai = load_config(OPENAI_ENV, web_root=tmp_path)

    with pytest.raises(ConfigError, match="exactly when"):
        replace(openai, openai=None)
    with pytest.raises(ConfigError, match="exactly when"):
        replace(load_config(VALID_ENV, web_root=tmp_path), openai=openai.openai)


def test_load_config_vault_root_defaults_to_none(tmp_path: Path) -> None:
    assert load_config(VALID_ENV, web_root=tmp_path).vault_root is None


def test_load_config_vault_root_inside_a_files_root(tmp_path: Path) -> None:
    env = {**VALID_ENV, "BRIDGE_FILE_ROOTS": "/data/vault", "BRIDGE_VAULT_ROOT": "/data/vault/"}

    assert load_config(env, web_root=tmp_path).vault_root == Path("/data/vault")


def test_load_config_vault_root_without_files_roots_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_VAULT_ROOT"):
        load_config({**VALID_ENV, "BRIDGE_VAULT_ROOT": "/data/vault"}, web_root=tmp_path)


SPEECH_OPENAI_ENV = {
    **{k: v for k, v in VALID_ENV.items() if k not in ("STT_URL", "TTS_URL")},
    "SPEECH_CLIENT": "openai",
    "SPEECH_OPENAI_BASE_URL": "http://127.0.0.1:8000/v1/",
    "SPEECH_OPENAI_TTS_MODEL": "speaches-ai/Kokoro-82M-v1.0-ONNX",
    "SPEECH_OPENAI_STT_MODEL": "Systran/faster-whisper-small",
}


def test_load_config_speech_client_defaults_to_jarvis(tmp_path: Path) -> None:
    config = load_config(VALID_ENV, web_root=tmp_path)

    assert config.speech_client == "jarvis"
    assert config.speech_openai is None


def test_load_config_speech_client_openai_reads_the_speech_server_settings(
    tmp_path: Path,
) -> None:
    config = load_config(SPEECH_OPENAI_ENV, web_root=tmp_path)

    assert config.speech_client == "openai"
    assert config.speech_openai == OpenAISpeechSettings(
        base_url="http://127.0.0.1:8000/v1",
        tts_model="speaches-ai/Kokoro-82M-v1.0-ONNX",
        stt_model="Systran/faster-whisper-small",
        api_key="",
        max_spoken_chars=DEFAULT_MAX_SPOKEN_CHARS,
    )


def test_load_config_speech_client_openai_needs_no_jarvis_speech_urls(tmp_path: Path) -> None:
    config = load_config(SPEECH_OPENAI_ENV, web_root=tmp_path)

    assert (config.stt_url, config.tts_url) == ("", "")


def test_load_config_speech_openai_optional_settings(tmp_path: Path) -> None:
    env = {
        **SPEECH_OPENAI_ENV,
        "SPEECH_OPENAI_API_KEY": " sk-speech-key ",
        "SPEECH_OPENAI_MAX_SPOKEN_CHARS": "120",
    }

    settings = load_config(env, web_root=tmp_path).speech_openai

    assert settings is not None
    assert (settings.api_key, settings.max_spoken_chars) == ("sk-speech-key", 120)


def test_load_config_speech_openai_key_is_kept_out_of_repr(tmp_path: Path) -> None:
    env = {**SPEECH_OPENAI_ENV, "SPEECH_OPENAI_API_KEY": "sk-speech-secret"}

    assert "sk-speech-secret" not in repr(load_config(env, web_root=tmp_path))


def test_load_config_speech_client_none_needs_no_speech_settings(tmp_path: Path) -> None:
    env = {k: v for k, v in VALID_ENV.items() if k not in ("STT_URL", "TTS_URL")}

    config = load_config({**env, "SPEECH_CLIENT": " None "}, web_root=tmp_path)

    assert config.speech_client == "none"
    assert (config.stt_url, config.tts_url, config.speech_openai) == ("", "", None)


def test_load_config_speech_client_jarvis_still_requires_its_urls(tmp_path: Path) -> None:
    env = {k: v for k, v in VALID_ENV.items() if k != "TTS_URL"}

    with pytest.raises(ConfigError, match="TTS_URL is not set"):
        load_config(env, web_root=tmp_path)


def test_load_config_unknown_speech_client_is_refused_naming_the_choices(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="SPEECH_CLIENT must be one of jarvis, openai, none"):
        load_config({**VALID_ENV, "SPEECH_CLIENT": "telepathy"}, web_root=tmp_path)


@pytest.mark.parametrize(
    ("overrides", "names"),
    [
        ({"SPEECH_OPENAI_BASE_URL": ""}, "SPEECH_OPENAI_BASE_URL is not set"),
        ({"SPEECH_OPENAI_TTS_MODEL": " "}, "SPEECH_OPENAI_TTS_MODEL is not set"),
        ({"SPEECH_OPENAI_STT_MODEL": " "}, "SPEECH_OPENAI_STT_MODEL is not set"),
        ({"SPEECH_OPENAI_BASE_URL": "127.0.0.1:8000/v1"}, "must be an absolute"),
        ({"SPEECH_OPENAI_BASE_URL": "http://h/v1/audio/speech"}, "drop /audio/speech"),
        ({"SPEECH_OPENAI_API_KEY": "changeme"}, "still a placeholder"),
        ({"SPEECH_OPENAI_MAX_SPOKEN_CHARS": "0"}, "SPEECH_OPENAI_MAX_SPOKEN_CHARS"),
        ({"SPEECH_OPENAI_MAX_SPOKEN_CHARS": "lots"}, "SPEECH_OPENAI_MAX_SPOKEN_CHARS"),
    ],
)
def test_load_config_speech_openai_refuses_bad_settings_naming_them(
    tmp_path: Path, overrides: dict[str, str], names: str
) -> None:
    with pytest.raises(ConfigError, match=names):
        load_config({**SPEECH_OPENAI_ENV, **overrides}, web_root=tmp_path)


@pytest.mark.parametrize("client", ["jarvis", "none"])
def test_bridge_config_refuses_speech_settings_that_do_not_match_the_client(
    tmp_path: Path, client: SpeechKind
) -> None:
    speech_openai = load_config(SPEECH_OPENAI_ENV, web_root=tmp_path)

    with pytest.raises(ConfigError, match="exactly when"):
        replace(speech_openai, speech_openai=None)
    with pytest.raises(ConfigError, match="exactly when"):
        replace(speech_openai, speech_client=client)


def test_load_config_without_an_attachment_root_turns_attachments_off(tmp_path: Path) -> None:
    """No root means no store, and a client then offers no paperclip."""
    config = load_config(VALID_ENV, web_root=tmp_path)

    assert config.attachment_root is None


def test_load_config_attachment_root_is_normalized(tmp_path: Path) -> None:
    env = {**VALID_ENV, "BRIDGE_ATTACHMENT_ROOT": " /srv/jarvis/attachments/ "}

    assert load_config(env, web_root=tmp_path).attachment_root == Path("/srv/jarvis/attachments")


def test_load_config_a_relative_attachment_root_is_refused(tmp_path: Path) -> None:
    """The agent reads it by path, so a path relative to whoever started the
    bridge is a file the agent will not find."""
    env = {**VALID_ENV, "BRIDGE_ATTACHMENT_ROOT": "attachments"}

    with pytest.raises(ConfigError, match="BRIDGE_ATTACHMENT_ROOT"):
        load_config(env, web_root=tmp_path)


def test_load_config_attachment_limits_default_to_the_stores(tmp_path: Path) -> None:
    config = load_config(VALID_ENV, web_root=tmp_path)

    assert config.attachment_limits == AttachmentLimits()


def test_load_config_attachment_limits_come_from_the_environment(tmp_path: Path) -> None:
    env = {
        **VALID_ENV,
        "BRIDGE_MAX_ATTACHMENT_BYTES": "1048576",
        "BRIDGE_MAX_TURN_ATTACHMENT_BYTES": "2097152",
        "BRIDGE_MAX_ATTACHMENT_STORE_BYTES": "4194304",
    }

    limits = load_config(env, web_root=tmp_path).attachment_limits

    assert (limits.max_bytes, limits.max_turn_bytes, limits.max_store_bytes) == (
        1048576,
        2097152,
        4194304,
    )


@pytest.mark.parametrize("value", ["0", "-1", "lots", "25 MB", "1.5"])
def test_load_config_an_unreadable_attachment_limit_is_refused(tmp_path: Path, value: str) -> None:
    """A limit that silently fell back to a default would be a limit the
    operator believes is in force and is not."""
    env = {**VALID_ENV, "BRIDGE_MAX_ATTACHMENT_BYTES": value}

    with pytest.raises(ConfigError, match="BRIDGE_MAX_ATTACHMENT_BYTES"):
        load_config(env, web_root=tmp_path)


def test_load_config_a_turn_limit_below_the_file_limit_is_refused(tmp_path: Path) -> None:
    """One file would pass the per-file check and then fail the per-turn one,
    so a file could be uploaded and never sendable."""
    env = {
        **VALID_ENV,
        "BRIDGE_MAX_ATTACHMENT_BYTES": "2000",
        "BRIDGE_MAX_TURN_ATTACHMENT_BYTES": "1000",
    }

    with pytest.raises(ConfigError, match="BRIDGE_MAX_TURN_ATTACHMENT_BYTES"):
        load_config(env, web_root=tmp_path)


def test_load_config_a_store_limit_below_the_file_limit_is_refused(tmp_path: Path) -> None:
    env = {
        **VALID_ENV,
        "BRIDGE_MAX_ATTACHMENT_BYTES": "2000",
        "BRIDGE_MAX_TURN_ATTACHMENT_BYTES": "2000",
        "BRIDGE_MAX_ATTACHMENT_STORE_BYTES": "1000",
    }

    with pytest.raises(ConfigError, match="BRIDGE_MAX_ATTACHMENT_STORE_BYTES"):
        load_config(env, web_root=tmp_path)
