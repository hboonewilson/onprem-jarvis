"""The resident speech worker as a process: start it, talk to it, read its replies.

`ResidentEngine` decides when to start, reuse or replace a worker; this module
only knows how to run one. See `docs/design/design-speech-resident-worker.md`.
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final, Protocol

from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.speech_worker.protocol import Reply, WorkerProtocolError, decode_reply

logger = get_logger(__name__)

WORKER_MODULE: Final = "onprem_jarvis.speech_worker"


class WorkerProcess(Protocol):
    """A running worker: request lines in, reply lines out."""

    def send(self, line: str) -> None:
        """Write one line; raise `OSError` if the worker is gone."""

    def readline(self) -> str:
        """Block for the next reply line; empty once the worker has exited."""

    def kill(self) -> None:
        """Stop the worker now."""


WorkerLauncher = Callable[[], WorkerProcess]


class SubprocessWorker:
    """The worker as a child process of the speech service.

    Args:
        python: The voice-models interpreter (torch, Whisper, Qwen).
        voice_models_dir: Working directory; the reference scripts live here.
        source_dir: The directory holding the `onprem_jarvis` package, for `PYTHONPATH`.
        env: Base environment.
        module: The module to run with `-m`.
    """

    def __init__(
        self,
        python: Path,
        voice_models_dir: Path,
        source_dir: Path,
        env: Mapping[str, str],
        module: str = WORKER_MODULE,
    ) -> None:
        self._process = subprocess.Popen(
            [str(python), "-m", module],
            cwd=voice_models_dir,
            env={**env, "PYTHONPATH": str(source_dir)},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

    def send(self, line: str) -> None:
        """Write one line."""
        assert self._process.stdin is not None
        self._process.stdin.write(line)
        self._process.stdin.flush()

    def readline(self) -> str:
        """Read one line; empty at EOF."""
        assert self._process.stdout is not None
        return self._process.stdout.readline()

    def kill(self) -> None:
        """Kill the process and reap it."""
        self._process.kill()
        self._process.wait()


#: `src/`, which holds only the `onprem_jarvis` package, so it is safe on `PYTHONPATH`.
SOURCE_DIR: Final = Path(__file__).resolve().parents[3]


def subprocess_launcher(
    python: Path, voice_models_dir: Path, module: str = WORKER_MODULE
) -> WorkerLauncher:
    """Launch real workers, finding `onprem_jarvis` from this installation."""
    return lambda: SubprocessWorker(python, voice_models_dir, SOURCE_DIR, dict(os.environ), module)


class RunningWorker:
    """One started worker and the queue its reader thread fills."""

    def __init__(self, process: WorkerProcess) -> None:
        self.process = process
        self.replies: queue.Queue[Reply | None] = queue.Queue()
        self.alive = True
        self.loaded = False  # set once the worker has announced `ready`
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while line := self.process.readline():
            try:
                self.replies.put(decode_reply(line))
            except WorkerProtocolError as error:
                logger.warning("speech.worker.reply.rejected", extra=log_fields(reason=str(error)))
        if self.alive:
            logger.warning("speech.worker.exited")
        self.alive = False
        self.replies.put(None)
