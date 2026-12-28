"""An in-process stand-in for the resident worker process.

Runs the real `serve()` loop on a thread with fake models, so the engine is
tested against the real wire protocol without torch or a subprocess.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from onprem_jarvis.speech.engine import ResidentEngine, WorkerSupervisor
from onprem_jarvis.speech_worker.protocol import Op, Reply, encode_reply, segment_path
from onprem_jarvis.speech_worker.serve import Cancelled, SegmentSink, serve


class FakeModels:
    """Transcribes to a fixed sentence; synthesizes in 3 units, polling for cancel.

    With `on_segment`, each unit is written to its own file as it finishes.
    """

    def __init__(self) -> None:
        self.unit_started = threading.Event()
        self.hold = threading.Event()  # set: synthesis waits between units
        self.hold_after_first_segment = False
        self.fail_with: Exception | None = None
        self.write_output = True
        self.texts: list[str] = []

    def transcribe(self, audio_path: Path, language: str) -> tuple[str, dict[str, float]]:
        if self.fail_with is not None:
            raise self.fail_with
        return f"  heard {audio_path.suffix}  ", {"transcription_seconds": 0.25}

    def synthesize(
        self,
        text: str,
        output_path: Path,
        speaker: str,
        instruct: str,
        cancelled: Callable[[], bool],
        on_segment: SegmentSink | None = None,
    ) -> dict[str, float]:
        for unit in range(3):
            self.unit_started.set()
            deadline = time.monotonic() + 5
            while self.hold.is_set() and not cancelled() and time.monotonic() < deadline:
                time.sleep(0.005)
            if cancelled():
                raise Cancelled
            if on_segment is not None:
                self._write(segment_path(output_path, unit), f"OggS:{speaker}:{unit}")
                on_segment(unit, f"Unit {unit}.", {"render_seconds": 0.5})
                if unit == 0 and self.hold_after_first_segment:
                    self.hold.set()  # the test clears it, or cancels
        self.texts.append(text)
        if on_segment is None:
            self._write(output_path, f"OggS:{speaker}")
        return {"synthesis_seconds": 5.0}

    def diagnostics(self) -> dict[str, float]:
        return {"allocated_mib": 5650.0}

    def _write(self, path: Path, content: str) -> None:
        # A worker the test killed mid-render may finish after the engine has
        # removed the request's temp dir; a real killed process could not.
        if self.write_output and path.parent.is_dir():
            path.write_bytes(content.encode())


class InThreadWorker:
    """`WorkerProcess` over an in-thread `serve()`.

    Args:
        models: What `serve` calls.
        announce: Send the `ready` event at start; False simulates a stuck load.
        mute: Swallow every reply; simulates a hung request.
        noise: Emit a malformed line and stale replies around the real ones.
    """

    def __init__(
        self,
        models: FakeModels,
        *,
        announce: bool = True,
        mute: bool = False,
        noise: bool = False,
    ) -> None:
        self._inbox: queue.Queue[str | None] = queue.Queue()
        self._outbox: queue.Queue[str] = queue.Queue()
        self._mute = mute
        self._noise = noise
        self.killed = False
        self.sent: list[str] = []
        if noise:
            self._outbox.put("not a protocol line\n")
        if announce:
            ready = Reply(None, ok=True, event="ready", diagnostics={"load_seconds": 2.0})
            self._outbox.put(encode_reply(ready) + "\n")
        self._thread = threading.Thread(target=self._run, args=(models,), daemon=True)
        self._thread.start()

    def _run(self, models: FakeModels) -> None:
        serve(models, self._lines(), self._write)
        self._outbox.put("")  # EOF

    def _lines(self) -> Iterator[str]:
        while (line := self._inbox.get()) is not None:
            yield line

    def _write(self, line: str) -> None:
        if self._noise:  # a stale reply for some earlier request comes first
            self._outbox.put(encode_reply(Reply(999, ok=True)) + "\n")
        if not self._mute:
            self._outbox.put(line)

    def send(self, line: str) -> None:
        if self.killed:
            raise BrokenPipeError("worker is gone")
        self.sent.append(line)
        self._inbox.put(line)

    def readline(self) -> str:
        return self._outbox.get()

    def kill(self) -> None:
        self.killed = True
        self._inbox.put(None)

    def break_pipe(self) -> None:
        """Make sends fail before the reader has seen the process exit."""
        self.killed = True

    def die(self) -> None:
        """Simulate the process exiting on its own, even mid-request."""
        self.kill()
        self._outbox.put("")


class Launcher:
    def __init__(self, models: FakeModels, **worker_options: bool) -> None:
        self.models = models
        self.options = worker_options
        self.workers: list[InThreadWorker] = []

    def __call__(self) -> InThreadWorker:
        worker = InThreadWorker(self.models, **self.options)
        self.workers.append(worker)
        return worker


def engine_for(
    launcher: Launcher,
    work_dir: Path,
    *,
    timeout_s: float = 5.0,
    start_timeout_s: float = 5.0,
    queue_wait_s: float = 5.0,
) -> ResidentEngine:
    worker = WorkerSupervisor(
        launcher,
        start_timeout_s=start_timeout_s,
        timeouts={Op.TRANSCRIBE: timeout_s, Op.SYNTHESIZE: timeout_s},
        queue_wait_s=queue_wait_s,
    )
    return ResidentEngine(worker, work_dir)
