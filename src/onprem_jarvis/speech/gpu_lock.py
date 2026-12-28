"""Serialize this service's GPU work, in step with the voice-models lock.

There are two layers, and this module is deliberately only the first:

1. **In-process**: one engine run at a time from this service, with a bounded
   wait so a queue of requests fails fast with 503 instead of piling up.
2. **Cross-process**: the reference scripts `flock` `<voice_models>/.gpu.lock`
   themselves, which is what serializes against the host's other speech jobs.

This module must *not* `flock` that file itself. `flock` locks belong to an
open file description, and the script opens the file anew, so a lock held here
would block the child it is waiting for until the script's own lock timeout.
See `docs/design/design-speech-gpu-lock.md`.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Final

from opentelemetry import metrics

from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.speech.exceptions import GpuBusyError

logger = get_logger(__name__)

_METER_NAME: Final = "onprem_jarvis.speech"
_WAIT_HISTOGRAM: Final = "speech.gpu_lock.wait"
_MS_PER_S: Final = 1000.0


class GpuLock:
    """Admits one GPU operation at a time from this process.

    Args:
        lock_path: The cross-process lock the scripts take. Reported in logs and
            errors so an operator can see who holds it; never locked here.
        wait_s: How long to queue for the GPU before giving up.
    """

    def __init__(self, lock_path: Path, wait_s: float) -> None:
        self._lock_path = lock_path
        self._wait_s = wait_s
        self._lock = threading.Lock()

    @contextmanager
    def hold(self, operation: str) -> Iterator[None]:
        """Hold the GPU for the duration of the `with` block.

        Args:
            operation: What the GPU is needed for, e.g. `transcribe`. Logged.

        Raises:
            GpuBusyError: If the GPU stays busy past the wait budget.
        """
        started = time.perf_counter()
        if not self._lock.acquire(timeout=self._wait_s):
            logger.warning(
                "speech.gpu_lock.busy",
                extra=log_fields(operation=operation, wait_s=self._wait_s),
            )
            raise GpuBusyError(
                f"GPU busy: {operation} waited {self._wait_s} s for another request from this "
                f"service. Retry later, or raise SPEECH_GPU_WAIT_S. Scripts additionally queue "
                f"on {self._lock_path} behind the host's other speech jobs."
            )
        wait_ms = (time.perf_counter() - started) * _MS_PER_S
        metrics.get_meter(_METER_NAME).create_histogram(
            _WAIT_HISTOGRAM, unit="ms", description="Time queued for the GPU in this service"
        ).record(wait_ms, {"operation": operation})
        logger.debug(
            "speech.gpu_lock.acquired", extra=log_fields(operation=operation, wait_ms=wait_ms)
        )
        try:
            yield
        finally:
            self._lock.release()
            logger.debug("speech.gpu_lock.released", extra=log_fields(operation=operation))
