"""The agent backends' settings: which backend answers turns, and how to reach it.

Split from `config`, which builds the whole `BridgeConfig` and calls the
parsers here for `AGENT_BACKEND` and each backend's own variables.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal
from urllib.parse import urlsplit, urlunsplit

from onprem_jarvis.bridge.config_values import HTTP_SCHEMES, required
from onprem_jarvis.core.env import is_placeholder
from onprem_jarvis.core.exceptions import ConfigError

#: The agent backends `AGENT_BACKEND` may name.
AgentKind = Literal["openclaw", "echo", "openai"]
DEFAULT_AGENT_BACKEND: Final[AgentKind] = "openclaw"
_AGENT_BACKENDS: Final[dict[str, AgentKind]] = {
    "openclaw": "openclaw",
    "echo": "echo",
    "openai": "openai",
}
#: The base session key when `AGENT_BACKEND=echo`; End session extends it.
ECHO_SESSION_KEY: Final = "echo"
#: The base session key when `AGENT_BACKEND=openai`; End session extends it.
OPENAI_SESSION_KEY: Final = "openai"
#: Default `OPENAI_SYSTEM_PROMPT`: the persona ahead of the brief prompt;
#: `{name}` becomes `BRIDGE_NAME`.
DEFAULT_SYSTEM_PROMPT: Final = "You are {name}, a helpful assistant the user talks to by voice."
#: Default `OPENAI_HISTORY_TURNS`: past exchanges sent with each turn.
DEFAULT_HISTORY_TURNS: Final = 20
_MAX_HISTORY_TURNS: Final = 200
_WS_SCHEMES: Final = {"http": "ws", "https": "wss", "ws": "ws", "wss": "wss"}


@dataclass(frozen=True)
class OpenClawSettings:
    """How to reach this machine's OpenClaw gateway.

    Attributes:
        gateway_url: Gateway WebSocket URL (`ws://` or `wss://`).
        gateway_token: Shared gateway token. Excluded from `repr`.
    """

    gateway_url: str
    gateway_token: str = field(repr=False)


@dataclass(frozen=True)
class OpenAISettings:
    """How to reach an OpenAI-compatible chat server (`AGENT_BACKEND=openai`).

    Attributes:
        base_url: The API root, e.g. `http://127.0.0.1:11434/v1` for Ollama;
            `/chat/completions` and `/models` are appended. No trailing slash.
        model: The model name the server knows, e.g. `qwen2.5:7b`.
        api_key: Bearer token; blank sends none (Ollama, llama.cpp). Excluded
            from `repr`.
        system_prompt: The persona; `{name}` becomes the bridge's name. Blank
            sends only the brief prompt.
        history_turns: Past exchanges sent with each turn; 0 sends none.
    """

    base_url: str
    model: str
    api_key: str = field(default="", repr=False)
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    history_turns: int = DEFAULT_HISTORY_TURNS


def agent_backend(raw: str) -> AgentKind:
    """The named agent backend; unset means OpenClaw."""
    kind = _AGENT_BACKENDS.get(raw.strip().lower() or DEFAULT_AGENT_BACKEND)
    if kind is None:
        raise ConfigError(
            f"AGENT_BACKEND must be one of {', '.join(_AGENT_BACKENDS)}; "
            "openclaw needs the OPENCLAW_* settings, openai the OPENAI_* settings, "
            "echo needs none."
        )
    return kind


def session_key(env: Mapping[str, str], backend: AgentKind) -> str:
    """The voice session's base key: OpenClaw's is configured, the others are fixed."""
    if backend == "openclaw":
        return required(env, "OPENCLAW_SESSION_KEY")
    return OPENAI_SESSION_KEY if backend == "openai" else ECHO_SESSION_KEY


def openclaw_settings(env: Mapping[str, str]) -> OpenClawSettings:
    """The gateway settings, required when OpenClaw is the backend."""
    return OpenClawSettings(
        gateway_url=_websocket_url(required(env, "OPENCLAW_GATEWAY_URL")),
        gateway_token=_token(required(env, "OPENCLAW_GATEWAY_TOKEN")),
    )


def openai_settings(env: Mapping[str, str]) -> OpenAISettings:
    """The chat server's settings, required when `AGENT_BACKEND=openai`."""
    base_url = required(env, "OPENAI_BASE_URL").rstrip("/")
    parts = urlsplit(base_url)
    if parts.scheme not in HTTP_SCHEMES or not parts.netloc:
        raise ConfigError(
            "OPENAI_BASE_URL must be an absolute http(s):// URL to the API root, "
            "e.g. http://127.0.0.1:11434/v1 for Ollama."
        )
    if base_url.endswith("/chat/completions"):
        raise ConfigError(
            "OPENAI_BASE_URL is the API root, not the endpoint: drop /chat/completions, "
            "e.g. http://127.0.0.1:11434/v1."
        )
    api_key = env.get("OPENAI_API_KEY", "").strip()
    if api_key and is_placeholder(api_key):
        raise ConfigError(
            "OPENAI_API_KEY is still a placeholder. Set the server's real key, or remove "
            "OPENAI_API_KEY for a server that needs none, such as Ollama."
        )
    system_prompt = env.get("OPENAI_SYSTEM_PROMPT")
    return OpenAISettings(
        base_url=base_url,
        model=required(env, "OPENAI_MODEL"),
        api_key=api_key,
        system_prompt=DEFAULT_SYSTEM_PROMPT if system_prompt is None else system_prompt.strip(),
        history_turns=_history_turns(env.get("OPENAI_HISTORY_TURNS", "")),
    )


def _history_turns(raw: str) -> int:
    """`OPENAI_HISTORY_TURNS`: unset means the default; 0 sends no history."""
    raw = raw.strip()
    if not raw:
        return DEFAULT_HISTORY_TURNS
    if not raw.isdigit() or int(raw) > _MAX_HISTORY_TURNS:
        raise ConfigError(
            f"OPENAI_HISTORY_TURNS must be a whole number from 0 to {_MAX_HISTORY_TURNS}: "
            "how many past exchanges go with each turn."
        )
    return int(raw)


def _token(raw: str) -> str:
    """Reject template placeholders, which would only fail later at the gateway."""
    if is_placeholder(raw):
        raise ConfigError(
            "OPENCLAW_GATEWAY_TOKEN is still a placeholder. Copy the real gateway token "
            "(operator.read + operator.write) into the bridge .env."
        )
    return raw


def _websocket_url(raw: str) -> str:
    """Map an http(s) or ws(s) gateway URL to its WebSocket form."""
    parts = urlsplit(raw)
    scheme = _WS_SCHEMES.get(parts.scheme)
    if scheme is None or not parts.netloc:
        raise ConfigError(
            "OPENCLAW_GATEWAY_URL must be an absolute http(s):// or ws(s):// URL, "
            "e.g. http://127.0.0.1:18789."
        )
    return urlunsplit(parts._replace(scheme=scheme))
