"""Start the worker: `python -m onprem_jarvis.speech_worker`, run from `~/voice_models`.

Holds the shared `.gpu.lock` for its whole life, loads both models, announces
`ready`, then serves requests until stdin closes. Imports torch (through
`models`), so it is excluded from mypy and coverage.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: How long to wait for `.gpu.lock` before giving up (another GPU job is running).
LOCK_WAIT_ENV = "SPEECH_WORKER_LOCK_WAIT_S"
_DEFAULT_LOCK_WAIT_S = 150.0


def main() -> int:
    # Protocol lines go to a private copy of stdout; fd 1 becomes stderr, so a
    # library that prints cannot corrupt the protocol stream.
    protocol = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    sys.path.insert(0, str(Path.cwd()))  # the reference scripts, imported by models

    from transcribe_opus import gpu_lock

    from onprem_jarvis.speech_worker.protocol import Event, Reply, encode_reply
    from onprem_jarvis.speech_worker.serve import serve

    def write(line: str) -> None:
        protocol.write(line)
        protocol.flush()

    with gpu_lock(timeout_seconds=float(os.environ.get(LOCK_WAIT_ENV, _DEFAULT_LOCK_WAIT_S))):
        from onprem_jarvis.speech_worker.models import ResidentModels

        models = ResidentModels()
        diagnostics = {"load_seconds": models.load_seconds, **models.diagnostics()}
        write(encode_reply(Reply(None, ok=True, event=Event.READY, diagnostics=diagnostics)) + "\n")
        return serve(models, sys.stdin, write)


if __name__ == "__main__":
    sys.exit(main())
