"""What `/ready` means.

Every asset the models need is present: the interpreter, the scripts, both
checkpoints, a GPU device and a work directory. A missing one would otherwise
surface only as a failed request. With the resident engine there is also a
live `worker` check: the worker has loaded both models and is still running.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.engine.qwen import RENDER_SCRIPT, TTS_SCRIPT
from onprem_jarvis.speech.engine.whisper import TRANSCRIBE_SCRIPT

logger = get_logger(__name__)

#: First NVIDIA device node; present on the host and under `--gpus all`.
GPU_DEVICE: Final = Path("/dev/nvidia0")
_WHISPER_MODEL: Final = Path("models/whisper-large-v3-turbo")
_QWEN_MODEL: Final = Path("models/Qwen3-TTS-12Hz-0.6B-CustomVoice")


@dataclass(frozen=True)
class ReadinessReport:
    """The outcome of one readiness check.

    Attributes:
        ready: True when every check passed.
        checks: Each check's name and whether it passed.
    """

    ready: bool
    checks: dict[str, bool]


def readiness_checks(config: SpeechConfig) -> dict[str, Path]:
    """Name every path the scripts need, rooted in the configured install.

    `tts_to_opus.py` is listed because the renderer imports it.
    """
    root = config.voice_models_dir
    return {
        "interpreter": config.python,
        "transcribe_script": root / TRANSCRIBE_SCRIPT,
        "tts_script": root / TTS_SCRIPT,
        "render_script": root / RENDER_SCRIPT,
        "whisper_model": root / _WHISPER_MODEL,
        "qwen_model": root / _QWEN_MODEL,
        "gpu_device": GPU_DEVICE,
        "work_dir": config.work_dir,
    }


Check = Path | Callable[[], bool]


class ReadinessProbe:
    """Checks that named paths exist, and asks any live checks.

    Args:
        checks: Check name to the path that must exist, or to a callable that
            reports health, such as the resident worker's `ready`.
    """

    def __init__(self, checks: Mapping[str, Check]) -> None:
        self._checks = dict(checks)
        self._last_ready: bool | None = None

    @traced
    def check(self) -> ReadinessReport:
        """Check every path now.

        Logs `speech.readiness.changed` only on a transition, since `/ready`
        is polled.

        Returns:
            Whether the service can serve, and which checks failed.
        """
        results = {name: _passes(check) for name, check in self._checks.items()}
        ready = all(results.values())
        if ready != self._last_ready:
            missing = [name for name, ok in results.items() if not ok]
            logger.info("speech.readiness.changed", extra=log_fields(ready=ready, missing=missing))
            self._last_ready = ready
        return ReadinessReport(ready=ready, checks=results)


def _passes(check: Check) -> bool:
    return check.exists() if isinstance(check, Path) else check()
