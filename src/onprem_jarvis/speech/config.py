"""Speech service configuration, parsed from the environment at the boundary.

The GPU lock path and the interpreter are derived from the voice-models
directory, not configured separately. The reference scripts resolve `.gpu.lock`
relative to their own directory, so any other lock path would silently stop
serializing against the host's other speech jobs. See
`docs/design/design-speech-gpu-lock.md`.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from typing import Final, Literal, TypeVar

from onprem_jarvis.core.env import is_placeholder
from onprem_jarvis.core.exceptions import ConfigError

Number = TypeVar("Number", int, float)

#: The live speech install: scripts, `.venv`, models and the shared lock.
#: Follows `$HOME` so no username is baked into the repo; override with
#: `SPEECH_VOICE_MODELS_DIR` when the install lives elsewhere.
DEFAULT_VOICE_MODELS_DIR: Final = Path.home() / "voice_models"
GPU_LOCK_FILENAME: Final = ".gpu.lock"
_VENV_PYTHON: Final = Path(".venv/bin/python")

_DEFAULT_HOST: Final = "127.0.0.1"
#: Hostnames that always mean this machine, so no DNS lookup decides it.
_LOOPBACK_NAMES: Final = frozenset({"localhost", "localhost.localdomain"})
_DEFAULT_PORT: Final = 8090
_DEFAULT_VOICES: Final = "Aiden,Ryan"
_DEFAULT_VOICE: Final = "Aiden"
#: Spoken-reply backstop. 400 chars is ~26 s of speech, ~16 s to render with the
#: predictor CUDA graph (0.62 s per second of audio); 200 before it (1.21 s).
# Worst case, two runaway units: ~67 s of audio, ~41 s resident, ~86 s cold.
_DEFAULT_MAX_SPOKEN_CHARS: Final = 400
#: Same ceiling OpenAI applies to transcription uploads.
_DEFAULT_MAX_UPLOAD_BYTES: Final = 25 * 1024 * 1024
#: Generous against measured costs (STT ~1.3 s, TTS ~16 s at 400 chars),
#: because the script itself may also wait on another job holding the lock.
# Worst case per request is GPU wait + operation timeout, and the bridge must
# outlast it (tests/unit/test_speech_timeouts_contract.py). Measured warm:
# STT 0.26 s; TTS ~16 s at the 400-char cap. Cold scripts add ~5 s each.
_DEFAULT_STT_TIMEOUT_S: Final = 30.0
_DEFAULT_TTS_TIMEOUT_S: Final = 90.0
#: Queue wait for the GPU (cold) or the resident worker before a 503.
_DEFAULT_GPU_WAIT_S: Final = 30.0
#: Lock wait (150 s) plus imports and both model loads (~6 s on a typical GPU host).
_DEFAULT_WORKER_START_TIMEOUT_S: Final = 300.0
#: `resident` keeps one warm worker; `cold` runs a reference script per request.
EngineKind = Literal["resident", "cold"]
_ENGINES: Final[dict[str, EngineKind]] = {"resident": "resident", "cold": "cold"}
ENGINES: Final = tuple(_ENGINES)
#: Shortest `SPEECH_API_TOKEN` accepted. The service may be reachable from
#: another machine over the tailnet, so a guessable token is worse than none:
#: it reads as protection without being any.
MIN_API_TOKEN_CHARS: Final = 24


@dataclass(frozen=True)
class SpeechConfig:
    """Validated settings for one speech service process.

    Attributes:
        voice_models_dir: Directory holding the live scripts, `.venv` and models.
        work_dir: Where per-request temporary files are created and removed.
        host: Interface to bind. Loopback; the bridge is co-located.
        port: Port to bind.
        voices: Qwen speakers callers may request.
        default_voice: Speaker used when a request names none.
        max_spoken_chars: Cap applied by `text_prep` before synthesis.
        max_upload_bytes: Largest accepted transcription upload.
        transcribe_timeout_s: Kill budget for one Whisper script run.
        synthesize_timeout_s: Kill budget for one Qwen script run.
        gpu_wait_s: How long a request may queue for the GPU before 503.
        engine: `resident` (one warm worker) or `cold` (a script per request).
        worker_start_timeout_s: Budget for the resident worker to load.
        api_token: Shared bearer token every route but `/health` requires.
            `None` leaves them open, which `from_env` allows only on a
            loopback `host`, where nothing else can reach the port.
            Excluded from `repr`.
    """

    voice_models_dir: Path
    work_dir: Path
    host: str
    port: int
    voices: tuple[str, ...]
    default_voice: str
    max_spoken_chars: int
    max_upload_bytes: int
    transcribe_timeout_s: float
    synthesize_timeout_s: float
    gpu_wait_s: float
    engine: EngineKind = "resident"
    worker_start_timeout_s: float = _DEFAULT_WORKER_START_TIMEOUT_S
    api_token: str | None = field(default=None, repr=False)

    @property
    def gpu_lock_path(self) -> Path:
        """The lock file the reference scripts take. Never a second one."""
        return self.voice_models_dir / GPU_LOCK_FILENAME

    @property
    def python(self) -> Path:
        """The interpreter that has torch, Whisper and Qwen installed."""
        return self.voice_models_dir / _VENV_PYTHON

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SpeechConfig:
        """Parse and validate settings from environment variables.

        Args:
            env: Usually `os.environ`.

        Returns:
            A validated config.

        Raises:
            ConfigError: If a value is malformed or inconsistent.
        """
        voices, default_voice = _voices(env)
        host = env.get("SPEECH_HOST", _DEFAULT_HOST)
        api_token = _api_token(env.get("SPEECH_API_TOKEN", ""))
        _refuse_open_network_bind(host, api_token)
        return cls(
            voice_models_dir=_voice_models_dir(env),
            work_dir=Path(env.get("SPEECH_WORK_DIR", tempfile.gettempdir())),
            host=host,
            port=_positive(env, "SPEECH_PORT", _DEFAULT_PORT, int),
            voices=voices,
            default_voice=default_voice,
            max_spoken_chars=_positive(env, "MAX_SPOKEN_CHARS", _DEFAULT_MAX_SPOKEN_CHARS, int),
            max_upload_bytes=_positive(
                env, "SPEECH_MAX_UPLOAD_BYTES", _DEFAULT_MAX_UPLOAD_BYTES, int
            ),
            transcribe_timeout_s=_positive(
                env, "SPEECH_STT_TIMEOUT_S", _DEFAULT_STT_TIMEOUT_S, float
            ),
            synthesize_timeout_s=_positive(
                env, "SPEECH_TTS_TIMEOUT_S", _DEFAULT_TTS_TIMEOUT_S, float
            ),
            gpu_wait_s=_positive(env, "SPEECH_GPU_WAIT_S", _DEFAULT_GPU_WAIT_S, float),
            engine=_engine(env),
            worker_start_timeout_s=_positive(
                env, "SPEECH_WORKER_START_TIMEOUT_S", _DEFAULT_WORKER_START_TIMEOUT_S, float
            ),
            api_token=api_token,
        )


def is_loopback_host(host: str) -> bool:
    """True when binding `host` can only be reached from this machine.

    Args:
        host: The value of `SPEECH_HOST`: an address or a name.

    Returns:
        True for `localhost` and any loopback address (127.0.0.0/8, ::1).
        A name other than `localhost` is treated as reachable, because
        resolving it here would make the answer depend on DNS.
    """
    name = host.strip().lower()
    if name in _LOOPBACK_NAMES:
        return True
    try:
        return ip_address(name.strip("[]")).is_loopback
    except ValueError:
        return False


def _refuse_open_network_bind(host: str, token: str | None) -> None:
    """Refuse a non-loopback bind with no token: that is an open speech service."""
    if token is not None or is_loopback_host(host):
        return
    raise ConfigError(
        f"SPEECH_HOST={host} is not loopback and SPEECH_API_TOKEN is unset, which would "
        "serve transcription and synthesis to anything that can reach this port. Set "
        "SPEECH_API_TOKEN (generate one with `openssl rand -base64 32`) and give the same "
        f"value to every calling bridge, or bind {_DEFAULT_HOST} to keep the service "
        "loopback-only."
    )


def _api_token(raw: str) -> str | None:
    """Read SPEECH_API_TOKEN: unset leaves the routes open, a weak one is refused."""
    token = raw.strip()
    if not token:
        return None
    if is_placeholder(token):
        raise ConfigError(
            "SPEECH_API_TOKEN is still a placeholder. Generate one with "
            "`openssl rand -base64 32`, or unset it to leave the service loopback-only."
        )
    if len(token) < MIN_API_TOKEN_CHARS:
        raise ConfigError(
            f"SPEECH_API_TOKEN is shorter than {MIN_API_TOKEN_CHARS} characters. Generate "
            "one with `openssl rand -base64 32`; this service may be reachable from another "
            "machine, where a guessable token protects nothing."
        )
    return token


def _voice_models_dir(env: Mapping[str, str]) -> Path:
    """Read SPEECH_VOICE_MODELS_DIR, which must be absolute."""
    path = Path(env.get("SPEECH_VOICE_MODELS_DIR", str(DEFAULT_VOICE_MODELS_DIR)))
    if not path.is_absolute():
        raise ConfigError(
            f"SPEECH_VOICE_MODELS_DIR must be an absolute path, got {path}. "
            f"Point it at the live install, normally {DEFAULT_VOICE_MODELS_DIR}."
        )
    return path


def _voices(env: Mapping[str, str]) -> tuple[tuple[str, ...], str]:
    """Read SPEECH_VOICES and TTS_VOICE, which must be one of them."""
    voices = _parse_voices(env.get("SPEECH_VOICES", _DEFAULT_VOICES))
    default_voice = env.get("TTS_VOICE", _DEFAULT_VOICE)
    if default_voice not in voices:
        raise ConfigError(
            f"TTS_VOICE={default_voice} is not in SPEECH_VOICES={','.join(voices)}. "
            "Add it to SPEECH_VOICES or pick one of those."
        )
    return voices, default_voice


def _engine(env: Mapping[str, str]) -> EngineKind:
    """Read SPEECH_ENGINE, refusing anything but the known engines."""
    raw = env.get("SPEECH_ENGINE", ENGINES[0])
    engine = _ENGINES.get(raw)
    if engine is None:
        raise ConfigError(
            f"SPEECH_ENGINE={raw!r} is not one of {', '.join(ENGINES)}. Use resident, "
            "or cold to run a reference script per request."
        )
    return engine


def _parse_voices(raw: str) -> tuple[str, ...]:
    """Split a comma-separated speaker list, refusing an empty one."""
    voices = tuple(name.strip() for name in raw.split(",") if name.strip())
    if not voices:
        raise ConfigError("SPEECH_VOICES is empty. Set it to e.g. 'Aiden,Ryan'.")
    return voices


def _positive(
    env: Mapping[str, str], name: str, default: Number, parse: Callable[[str], Number]
) -> Number:
    """Read a strictly positive number from `env`, or `default` when unset."""
    raw = env.get(name)
    if raw is None:
        return default
    try:
        value = parse(raw)
    except ValueError as error:
        raise ConfigError(f"{name}={raw!r} is not a number. Unset it or give a number.") from error
    if value <= 0:
        raise ConfigError(f"{name}={raw!r} must be greater than zero.")
    return value
