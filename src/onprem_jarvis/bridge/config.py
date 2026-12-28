"""Bridge configuration: one `.env` per bridge, parsed once, failing fast.

Raw environment strings are turned into a typed, frozen `BridgeConfig` at the
edge, so nothing deeper in the bridge ever reads `os.environ`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

from onprem_jarvis.bridge.attachment_limits import AttachmentLimits
from onprem_jarvis.bridge.config_agents import (
    DEFAULT_AGENT_BACKEND,
    AgentKind,
    OpenAISettings,
    OpenClawSettings,
    agent_backend,
    openai_settings,
    openclaw_settings,
    session_key,
)
from onprem_jarvis.bridge.config_attachments import (
    parse_attachment_limits,
    parse_attachment_root,
)
from onprem_jarvis.bridge.config_speech import (
    DEFAULT_SPEECH_CLIENT,
    OpenAISpeechSettings,
    SpeechKind,
    openai_speech_settings,
    speech_client,
)
from onprem_jarvis.bridge.config_values import HTTP_SCHEMES, required
from onprem_jarvis.bridge.file_roots import parse_file_roots, parse_vault_root
from onprem_jarvis.bridge.origins import parse_origins
from onprem_jarvis.bridge.trust import TrustedProxy, parse_trust_proxy
from onprem_jarvis.core.env import is_client_name, is_placeholder
from onprem_jarvis.core.exceptions import ConfigError

#: Default `VOICE_BRIEF_PROMPT`. Spoken-reply length is set here, not in code
#: (docs/design/design-bridge-brief-prompt.md).
DEFAULT_BRIEF_PROMPT: Final = (
    "Answer out loud in 1-3 short sentences. This reply will be spoken aloud, "
    "so write prose only: no Markdown, no code blocks, no tables, no file "
    "paths and no URLs. If the full answer needs more, say the short version "
    "and offer to go deeper."
)
DEFAULT_TTS_VOICE: Final = "Aiden"
#: Sent to the speech service as `X-Jarvis-Client` so its logs can attribute a
#: queue wait to one bridge. A name, not an address.
DEFAULT_SPEECH_CLIENT_NAME: Final = "bridge"
#: What the page calls this bridge until `BRIDGE_NAME` says otherwise.
DEFAULT_BRIDGE_NAME: Final = "Jarvis"
_MAX_BRIDGE_NAME: Final = 40
_MIN_PORT: Final = 1
_MAX_PORT: Final = 65535


@dataclass(frozen=True)
class BridgeConfig:
    """Everything the bridge needs to start.

    Attributes:
        port: Loopback port to listen on; `tailscale serve` fronts it.
        session_key: The voice session's base key, separate from Telegram's;
            `echo` or `openai` for those backends.
        stt_url: Full speech-to-text endpoint URL; blank unless
            `speech_client` is `jarvis`, which is the only client that uses it.
        tts_url: Full text-to-speech endpoint URL; blank as for `stt_url`.
        tts_voice: Voice name passed to TTS, whichever client speaks.
        speech_api_token: Bearer token for a speech service reached over the
            tailnet (`SPEECH_API_TOKEN`). Empty for a loopback service that
            requires none. Excluded from `repr`.
        speech_client_name: This machine's short name, sent with every speech
            request so the speech logs can attribute GPU waits.
        voice_brief_prompt: Instruction prefixed to every agent-bound
            message so spoken replies stay short. Blank disables it.
        web_root: Directory of static browser files to serve.
        allowed_users: Tailnet logins (casefolded) allowed to open `/ws`, as
            sent by `tailscale serve` in `Tailscale-User-Login`.
        allowed_origins: App origins allowed to open `/ws` besides the
            bridge's own (`BRIDGE_ALLOWED_ORIGINS`), e.g. Obsidian's.
        trust_proxy: The front end whose `Tailscale-User-Login` header the
            bridge believes (`BRIDGE_TRUST_PROXY`). Nothing is trusted unless
            this names `tailscale`, and then `/ws` and `/api/` are refused.
        state_dir: Where the bridge keeps the current voice session key
            across restarts (`BRIDGE_STATE_DIR`); `None` keeps it in memory.
        file_roots: The folders the Files tab may show (`BRIDGE_FILE_ROOTS`,
            comma-separated absolute paths), mounted read-only at the same
            paths; empty turns the Files tab off.
        vault_root: The Obsidian vault's folder, inside a Files root
            (`BRIDGE_VAULT_ROOT`); the plug-in maps note paths onto it.
        attachment_root: Where uploaded files go
            (`BRIDGE_ATTACHMENT_ROOT`), readable by the agent at that same
            path; `None` turns attachments off, and clients then offer no
            paperclip. Unlike a Files root it is **written** by the bridge,
            and everything in it is deleted on End session and at startup.
        attachment_limits: How large an upload, a turn's uploads, and the
            whole store may be.
        name: What the page calls this machine and its assistant, in the tab
            title, header and replies (`BRIDGE_NAME`), e.g. Relay or Jarvis.
        agent_backend: Which agent answers turns (`AGENT_BACKEND`).
        openclaw: The gateway settings, present exactly when `agent_backend`
            is `openclaw`.
        openai: The chat server's settings, present exactly when
            `agent_backend` is `openai`.
        speech_client: Who hears and speaks for this bridge (`SPEECH_CLIENT`):
            this project's speech service, any OpenAI-compatible one, or
            nothing at all.
        speech_openai: The speech server's settings, present exactly when
            `speech_client` is `openai`.

    Raises:
        ConfigError: A backend's or client's settings are missing for it, or
            set for another one.
    """

    port: int
    session_key: str
    stt_url: str
    tts_url: str
    tts_voice: str
    voice_brief_prompt: str
    web_root: Path
    allowed_users: frozenset[str]
    state_dir: Path | None = None
    file_roots: tuple[Path, ...] = ()
    vault_root: Path | None = None
    attachment_root: Path | None = None
    attachment_limits: AttachmentLimits = field(default_factory=AttachmentLimits)
    allowed_origins: frozenset[str] = frozenset()
    trust_proxy: TrustedProxy = TrustedProxy.NONE
    speech_api_token: str = field(default="", repr=False)
    speech_client_name: str = DEFAULT_SPEECH_CLIENT_NAME
    name: str = DEFAULT_BRIDGE_NAME
    agent_backend: AgentKind = DEFAULT_AGENT_BACKEND
    openclaw: OpenClawSettings | None = None
    openai: OpenAISettings | None = None
    speech_client: SpeechKind = DEFAULT_SPEECH_CLIENT
    speech_openai: OpenAISpeechSettings | None = None

    def __post_init__(self) -> None:
        for kind, settings in (("openclaw", self.openclaw), ("openai", self.openai)):
            if (self.agent_backend == kind) != (settings is not None):
                raise ConfigError(
                    f"AGENT_BACKEND={self.agent_backend} needs {kind} settings exactly when it "
                    f"is {kind}. This is a bug in how the config was built."
                )
        if (self.speech_client == "openai") != (self.speech_openai is not None):
            raise ConfigError(
                f"SPEECH_CLIENT={self.speech_client} needs the SPEECH_OPENAI_* settings exactly "
                "when it is openai. This is a bug in how the config was built."
            )


def load_config(env: Mapping[str, str], *, web_root: Path) -> BridgeConfig:
    """Build a `BridgeConfig` from environment-style values.

    Args:
        env: Variable names to values, e.g. `os.environ` merged over a `.env`.
        web_root: Directory of static browser files.

    Returns:
        The validated configuration.

    Raises:
        ConfigError: A required value is missing, blank, malformed, or still a
            placeholder. The message names the variable but never its value.
    """
    if not web_root.is_dir():
        raise ConfigError(
            f"Bridge web root {web_root} is not a directory. Point it at the repo's web/ folder."
        )
    backend = agent_backend(env.get("AGENT_BACKEND", ""))
    openclaw = backend == "openclaw"
    speech = speech_client(env.get("SPEECH_CLIENT", ""))
    roots = parse_file_roots(env.get("BRIDGE_FILE_ROOTS", ""))
    return BridgeConfig(
        port=_port(required(env, "BRIDGE_PORT")),
        agent_backend=backend,
        openclaw=openclaw_settings(env) if openclaw else None,
        openai=openai_settings(env) if backend == "openai" else None,
        session_key=session_key(env, backend),
        speech_client=speech,
        speech_openai=openai_speech_settings(env) if speech == "openai" else None,
        stt_url=_http_url(env, "STT_URL") if speech == "jarvis" else "",
        tts_url=_http_url(env, "TTS_URL") if speech == "jarvis" else "",
        tts_voice=env.get("TTS_VOICE", "").strip() or DEFAULT_TTS_VOICE,
        voice_brief_prompt=_brief_prompt(env),
        web_root=web_root,
        allowed_users=_allowed_users(required(env, "BRIDGE_ALLOWED_USERS")),
        allowed_origins=parse_origins(env.get("BRIDGE_ALLOWED_ORIGINS", "")),
        trust_proxy=parse_trust_proxy(env.get("BRIDGE_TRUST_PROXY", "")),
        state_dir=Path(raw) if (raw := env.get("BRIDGE_STATE_DIR", "").strip()) else None,
        file_roots=roots,
        vault_root=parse_vault_root(env.get("BRIDGE_VAULT_ROOT", ""), roots),
        attachment_root=parse_attachment_root(env.get("BRIDGE_ATTACHMENT_ROOT", "")),
        attachment_limits=parse_attachment_limits(env),
        speech_api_token=_token_or_blank(env, "SPEECH_API_TOKEN"),
        speech_client_name=_client_name(env.get("SPEECH_CLIENT_NAME", "")),
        name=_bridge_name(env.get("BRIDGE_NAME", "")),
    )


def _brief_prompt(env: Mapping[str, str]) -> str:
    """`VOICE_BRIEF_PROMPT`: unset means the default, blank means none."""
    # Blank is a deliberate opt-out, so an unset variable and an empty one
    # must not mean the same thing here.
    if "VOICE_BRIEF_PROMPT" not in env:
        return DEFAULT_BRIEF_PROMPT
    return env["VOICE_BRIEF_PROMPT"].strip()


def _bridge_name(raw: str) -> str:
    """The name the page shows; any text, as it is escaped into the page."""
    name = raw.strip()
    if len(name) > _MAX_BRIDGE_NAME:
        raise ConfigError(
            f"BRIDGE_NAME is {len(name)} characters; keep it to {_MAX_BRIDGE_NAME}, "
            "e.g. this machine's name or role, such as Relay."
        )
    return name or DEFAULT_BRIDGE_NAME


def _token_or_blank(env: Mapping[str, str], key: str) -> str:
    """An optional shared token: blank when unset, never a placeholder."""
    raw = env.get(key, "").strip()
    if raw and is_placeholder(raw):
        raise ConfigError(
            f"{key} is still a placeholder. Copy the real token from the speech machine's "
            f"speech .env, or remove {key} if that service needs none."
        )
    return raw


def _client_name(raw: str) -> str:
    """This machine's name for the speech logs; the default suits one bridge."""
    name = raw.strip()
    if not name:
        return DEFAULT_SPEECH_CLIENT_NAME
    # The speech service replaces any other name with `unknown`; refusing it
    # here says so while the operator is still looking.
    if not is_client_name(name):
        raise ConfigError(
            "SPEECH_CLIENT_NAME must be 1-32 characters of letters, digits, dot, dash or "
            "underscore, e.g. relay or gpu-host. It is a name, not an address."
        )
    return name


def _allowed_users(raw: str) -> frozenset[str]:
    """Parse a comma-separated list of tailnet logins."""
    users = frozenset(user.strip().casefold() for user in raw.split(",") if user.strip())
    if not users:
        raise ConfigError(
            "BRIDGE_ALLOWED_USERS lists no logins. Set it to your tailnet login, "
            "e.g. the Tailscale-User-Login shown by `tailscale whois`."
        )
    return users


def _port(raw: str) -> int:
    """Parse a TCP port."""
    if not raw.isdigit() or not _MIN_PORT <= int(raw) <= _MAX_PORT:
        raise ConfigError(f"BRIDGE_PORT must be an integer in {_MIN_PORT}-{_MAX_PORT}.")
    return int(raw)


def _http_url(env: Mapping[str, str], key: str) -> str:
    """Return a required absolute http(s) URL."""
    raw = required(env, key)
    parts = urlsplit(raw)
    if parts.scheme not in HTTP_SCHEMES or not parts.netloc:
        raise ConfigError(f"{key} must be an absolute http(s):// URL to the speech service.")
    return raw
