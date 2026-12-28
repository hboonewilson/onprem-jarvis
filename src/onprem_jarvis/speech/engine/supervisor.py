"""Supervises the resident speech worker: one request at a time, restarted when it fails.

Split from `resident`, which decides what to ask the worker; this decides how:
queueing for it within a wait budget, starting it, timing each request out,
passing cancellation through, and replacing it after a death, a timeout or a
CUDA fault.
"""

from __future__ import annotations

import dataclasses
import itertools
import queue
import threading
import time
from collections.abc import Callable, Mapping
from typing import Final

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.speech.engine.worker_process import RunningWorker, WorkerLauncher
from onprem_jarvis.speech.exceptions import (
    EngineFailedError,
    EngineTimeoutError,
    GpuBusyError,
    SpeechCancelledError,
)
from onprem_jarvis.speech_worker.protocol import (
    Event,
    Op,
    Reply,
    ReplyError,
    Request,
    encode_request,
)

logger = get_logger(__name__)

#: How often a waiting request looks at its cancel flag and its deadline.
POLL_S: Final = 0.05

#: Called with each `segment` event of a request, on the requesting thread.
OnEvent = Callable[[Reply], None]


class WorkerSupervisor:
    """Runs requests on one worker process, starting and replacing it as needed.

    Args:
        launch: Starts a worker process.
        start_timeout_s: Budget for the worker to load its models.
        timeouts: Budget for one request, by op.
        queue_wait_s: How long a request may wait for the worker before it is
            refused as busy.
    """

    def __init__(
        self,
        launch: WorkerLauncher,
        *,
        start_timeout_s: float,
        timeouts: Mapping[Op, float],
        queue_wait_s: float,
    ) -> None:
        self._launch = launch
        self._start_timeout_s = start_timeout_s
        self._timeouts = dict(timeouts)
        self._queue_wait_s = queue_wait_s
        self._lock = threading.Lock()
        self._worker: RunningWorker | None = None
        self._ids = itertools.count(1)

    def start(self) -> None:
        """Start the worker now rather than on the first request.

        Raises:
            EngineFailedError: The worker exited or did not load in time.
        """
        with self._lock:
            self._ensure_started()

    def ready(self) -> bool:
        """True while a worker is loaded and alive. Never blocks."""
        worker = self._worker
        return worker is not None and worker.alive and worker.loaded

    @traced
    def call(
        self,
        op: Op,
        params: dict[str, str],
        cancel: threading.Event | None,
        on_event: OnEvent | None = None,
    ) -> Reply:
        """Run one request and return its final reply, with `queue_seconds` added.

        `on_event` sees each `segment` event first. If it raises, the request
        is cancelled and the exception propagates once the worker has stopped.

        Raises:
            GpuBusyError: The worker stayed busy past the wait budget.
            SpeechCancelledError: `cancel` was set, queued or running.
            EngineFailedError: The worker failed, died or did not start.
            EngineTimeoutError: No answer within the budget; the worker is replaced.
        """
        queued = time.monotonic()
        self._acquire(op, cancel)
        queue_seconds = time.monotonic() - queued
        try:
            worker = self._ensure_started()
            request = Request(next(self._ids), op, params)
            logger.info(
                "speech.worker.request.started",
                extra=log_fields(worker_request_id=request.id, op=op, queue_seconds=queue_seconds),
            )
            self._send(worker, request)
            reply = self._await(worker, request, cancel, on_event)
        finally:
            self._lock.release()
        diagnostics = {**reply.diagnostics, "queue_seconds": queue_seconds}
        return dataclasses.replace(reply, diagnostics=diagnostics)

    def _acquire(self, op: Op, cancel: threading.Event | None) -> None:
        """Queue for the worker, giving up if the caller cancels or the wait runs out."""
        deadline = time.monotonic() + self._queue_wait_s
        while not self._lock.acquire(timeout=POLL_S):
            if cancel is not None and cancel.is_set():
                logger.info("speech.request.cancelled", extra=log_fields(op=op, stage="queued"))
                raise SpeechCancelledError(f"{op} was cancelled while queued.")
            if time.monotonic() >= deadline:
                raise GpuBusyError(
                    f"The speech worker stayed busy for {self._queue_wait_s} s. Retry, or raise "
                    "SPEECH_GPU_WAIT_S."
                )

    def _ensure_started(self) -> RunningWorker:
        if self._worker is not None and self._worker.alive:
            return self._worker
        started = time.monotonic()
        worker = RunningWorker(self._launch())
        self._worker = worker
        try:
            ready = worker.replies.get(timeout=self._start_timeout_s)
        except queue.Empty:
            ready = None
        if ready is None or ready.event != Event.READY:
            self._discard(worker, "start_failed")
            raise EngineFailedError(
                f"The speech worker did not report ready within {self._start_timeout_s} s. "
                "Check the speech service log for the worker's stderr, and that nothing "
                "else holds ~/voice_models/.gpu.lock."
            )
        worker.loaded = True
        logger.info(
            "speech.worker.started",
            extra=log_fields(wall_seconds=time.monotonic() - started, **ready.diagnostics),
        )
        return worker

    def _send(self, worker: RunningWorker, request: Request) -> None:
        try:
            worker.process.send(encode_request(request) + "\n")
        except OSError as error:
            self._discard(worker, "send_failed")
            raise EngineFailedError(
                "The speech worker had exited. It restarts on the next request."
            ) from error

    def _await(
        self,
        worker: RunningWorker,
        request: Request,
        cancel: threading.Event | None,
        on_event: OnEvent | None,
    ) -> Reply:
        """The request's final reply, delivering its segments and passing on a cancel.

        A failure in `on_event` cancels the request; it is raised only once the
        worker has answered, so the worker is never left mid-request.
        """
        deadline = time.monotonic() + self._timeouts[request.op]
        cancel_sent = False
        failure: Exception | None = None
        while True:
            stop = failure is not None or (cancel is not None and cancel.is_set())
            if stop and not cancel_sent:
                self._send(worker, Request(request.id, Op.CANCEL))
                cancel_sent = True
            reply = self._next_reply(worker, request, deadline)
            if reply is None:
                continue
            if reply.event == Event.SEGMENT:
                if failure is None and on_event is not None:
                    failure = _deliver(on_event, reply)
                continue
            if failure is not None:
                raise failure
            return self._result(worker, request.op, reply)

    def _next_reply(self, worker: RunningWorker, request: Request, deadline: float) -> Reply | None:
        """`request`'s next reply, or None if none came within one poll.

        Raises:
            EngineTimeoutError: The deadline passed; the worker is replaced.
            EngineFailedError: The worker exited.
        """
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self._discard(worker, "timed_out")
            raise EngineTimeoutError(
                f"The speech worker did not finish {request.op} within "
                f"{self._timeouts[request.op]} s, so it was restarted."
            )
        try:
            reply = worker.replies.get(timeout=min(POLL_S, remaining))
        except queue.Empty:
            return None
        if reply is None:
            self._discard(worker, "exited")
            raise EngineFailedError(
                f"The speech worker exited during {request.op}. It restarts on the next "
                "request; its stderr is in the speech service log."
            )
        return reply if reply.id == request.id else None

    def _result(self, worker: RunningWorker, op: Op, reply: Reply) -> Reply:
        logger.info(
            "speech.worker.request.completed",
            extra=log_fields(worker_request_id=reply.id, op=op, ok=reply.ok),
        )
        if reply.ok:
            return reply
        if reply.error == ReplyError.CANCELLED:
            logger.info("speech.request.cancelled", extra=log_fields(op=op, stage="running"))
            raise SpeechCancelledError(f"{op} was cancelled while running.")
        if reply.fatal:
            self._discard(worker, "fatal")
        raise EngineFailedError(
            f"The speech worker failed {op} with {reply.detail or 'an unknown error'}. "
            "Its stderr in the speech service log has the stack."
        )

    def _discard(self, worker: RunningWorker, reason: str) -> None:
        logger.warning("speech.worker.discarded", extra=log_fields(reason=reason))
        worker.alive = False
        worker.process.kill()
        self._worker = None


def _deliver(on_event: OnEvent, reply: Reply) -> Exception | None:
    """Pass one segment to `on_event`; its failure is returned, to raise once the worker stops."""
    try:
        on_event(reply)
    except Exception as error:  # stop the worker first, then raise it
        return error
    return None
