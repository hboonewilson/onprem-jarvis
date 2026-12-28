"""Run a reference speech script as a subprocess.

The service's own virtualenv has no torch. Each script runs with the live
install's interpreter, from the live install's directory, so the script
resolves its models and its `.gpu.lock` exactly as it does when the host's
other speech jobs run it.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Protocol

from opentelemetry import trace

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.speech.exceptions import EngineFailedError, EngineTimeoutError

logger = get_logger(__name__)

#: Enough of a traceback to diagnose a failure without flooding the log.
_STDERR_TAIL_CHARS: Final = 1000
_DIAGNOSTIC_LINE: Final = re.compile(r"^([a-z_]+)=(\d+(?:\.\d+)?)$")


@dataclass(frozen=True)
class ScriptResult:
    """What a script printed. Callers decide which stream is safe to log.

    Attributes:
        stdout: Standard output. For Whisper this *is* the transcript.
        stderr: Standard error.
    """

    stdout: str
    stderr: str


class ScriptRunner(Protocol):
    """Runs one reference script to completion."""

    def run(self, script: str, args: Sequence[str], timeout_s: float) -> ScriptResult:
        """Run `script` with `args`, killing it after `timeout_s`."""


class SubprocessScriptRunner:
    """Runs scripts with the voice-models interpreter, from that directory.

    Args:
        voice_models_dir: The live install holding the scripts.
        python: The interpreter with torch, Whisper and Qwen installed.
        run_process: `subprocess.run`, injectable for tests.
    """

    def __init__(
        self,
        voice_models_dir: Path,
        python: Path,
        run_process: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self._voice_models_dir = voice_models_dir
        self._python = python
        self._run_process = run_process

    @traced
    def run(self, script: str, args: Sequence[str], timeout_s: float) -> ScriptResult:
        """Run `script` to completion.

        Args:
            script: Filename inside the voice-models directory.
            args: Command-line arguments. Never put user text here: argv is
                visible in `ps`. Pass text through a file.
            timeout_s: Kill the script after this many seconds.

        Returns:
            The script's stdout and stderr.

        Raises:
            EngineTimeoutError: If the script ran past `timeout_s`.
            EngineFailedError: If it could not start or exited non-zero.
        """
        trace.get_current_span().set_attribute("speech.script", script)
        command = [str(self._python), str(self._voice_models_dir / script), *args]
        completed = self._invoke(script, command, timeout_s)
        if completed.returncode != 0:
            stderr_tail = completed.stderr.strip()[-_STDERR_TAIL_CHARS:]
            logger.error(
                "speech.script.failed",
                extra=log_fields(
                    script=script, returncode=completed.returncode, stderr_tail=stderr_tail
                ),
            )
            # Constant, path-free: this message is echoed to the caller in the
            # 502 body, and stderr carries temp and home directory paths.
            raise EngineFailedError(
                f"{script} exited with status {completed.returncode}. The reason is in this "
                "service's speech.script.failed log line, with the stderr tail; retry, and "
                "if it keeps failing read that log on the speech machine."
            )
        logger.debug("speech.script.completed", extra=log_fields(script=script))
        return ScriptResult(stdout=completed.stdout, stderr=completed.stderr)

    def _invoke(
        self, script: str, command: list[str], timeout_s: float
    ) -> subprocess.CompletedProcess[str]:
        """Start the process, translating launch failures into engine errors."""
        kwargs: dict[str, Any] = {
            "cwd": self._voice_models_dir,
            "capture_output": True,
            "text": True,
            "timeout": timeout_s,
            "check": False,
        }
        try:
            return self._run_process(command, **kwargs)
        except subprocess.TimeoutExpired as error:
            logger.error(
                "speech.script.timed_out", extra=log_fields(script=script, timeout_s=timeout_s)
            )
            raise EngineTimeoutError(
                f"{script} did not finish within {timeout_s} s and was killed. It may have "
                "been queued on the GPU lock behind another job; retry, or raise the timeout."
            ) from error
        except FileNotFoundError as error:
            logger.error(
                "speech.script.unstartable",
                extra=log_fields(script=script, python=str(self._python), reason=str(error)),
            )
            raise EngineFailedError(
                f"Could not start {script}: its interpreter or script file is missing. On the "
                "speech machine, check SPEECH_VOICE_MODELS_DIR points at the live install and "
                "that its .venv exists; the speech.script.unstartable log line names the path."
            ) from error


def parse_diagnostics(output: str) -> dict[str, float]:
    """Extract the scripts' numeric `key=value` timing lines.

    Only numeric values are kept, so paths and free text never reach a log.

    Args:
        output: A script stream known not to carry user content.

    Returns:
        A mapping such as `{"model_load_seconds": 1.5}`.
    """
    diagnostics: dict[str, float] = {}
    for line in output.splitlines():
        match = _DIAGNOSTIC_LINE.match(line.strip())
        if match:
            diagnostics[match.group(1)] = float(match.group(2))
    return diagnostics
