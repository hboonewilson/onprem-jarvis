"""The worker's request loop, independent of torch so it can be tested.

One request runs at a time on the calling thread. A reader thread takes lines
off stdin as they arrive, so a `cancel` is seen while a synthesis runs; the
models poll `cancelled()` between synthesis units. A `segments` synthesis
announces each unit's file with a `segment` event as soon as it is written.
"""

from __future__ import annotations

import queue
import sys
import threading
import traceback
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Final, Protocol, TypeAlias

from onprem_jarvis.speech_worker.protocol import (
    SEGMENTS_ON,
    Event,
    Op,
    Reply,
    ReplyError,
    Request,
    WorkerProtocolError,
    decode_request,
    encode_reply,
)

#: Exit status after a fatal (CUDA) failure, so the service restarts the worker.
FATAL_EXIT: Final = 3

#: Told each unit's index, its text and timings once its file (`segment_path`) is written.
SegmentSink: TypeAlias = Callable[[int, str, dict[str, float]], None]


class Cancelled(Exception):  # noqa: N818 - a signal, not an error
    """Raised by the models when `cancelled()` turned true mid-request."""


class Models(Protocol):
    """Whisper and Qwen, loaded once."""

    def transcribe(self, audio_path: Path, language: str) -> tuple[str, dict[str, float]]:
        """Return the transcript of `audio_path` and timing diagnostics."""

    def synthesize(
        self,
        text: str,
        output_path: Path,
        speaker: str,
        instruct: str,
        cancelled: Callable[[], bool],
        on_segment: SegmentSink | None = None,
    ) -> dict[str, float]:
        """Write `text` as Ogg/Opus to `output_path`; raise `Cancelled` if asked to stop.

        With `on_segment`, write each unit to its own `segment_path` file
        instead, and report each one as soon as it is written.
        """

    def diagnostics(self) -> dict[str, float]:
        """Current health numbers, such as VRAM in use."""


def is_fatal(error: BaseException) -> bool:
    """A CUDA fault leaves the process unusable: never retry it in place."""
    return "OutOfMemory" in type(error).__name__ or "cuda" in str(error).lower()


def serve(models: Models, lines: Iterable[str], write: Callable[[str], None]) -> int:
    """Answer requests from `lines` until they end, or a fatal failure.

    Args:
        models: Does the GPU work.
        lines: Request lines, normally stdin.
        write: Sends one reply line, newline included.

    Returns:
        The process exit status: 0 when `lines` ended, `FATAL_EXIT` otherwise.
    """
    pending: queue.Queue[Request | None] = queue.Queue()
    cancelled: set[int] = set()
    threading.Thread(target=_read, args=(lines, pending, cancelled), daemon=True).start()
    while (request := pending.get()) is not None:
        reply = _handle(models, request, cancelled, write)
        cancelled.discard(request.id)
        write(encode_reply(reply) + "\n")
        if reply.fatal:
            return FATAL_EXIT
    return 0


def _read(lines: Iterable[str], pending: queue.Queue[Request | None], cancelled: set[int]) -> None:
    try:
        for line in lines:
            try:
                request = decode_request(line)
            except WorkerProtocolError as error:
                print(f"speech_worker.request.rejected: {error}", file=sys.stderr)
                continue
            if request.op == Op.CANCEL:
                cancelled.add(request.id)
            else:
                pending.put(request)
    finally:
        pending.put(None)


def _handle(
    models: Models, request: Request, cancelled: set[int], write: Callable[[str], None]
) -> Reply:
    if request.id in cancelled:
        return Reply(request.id, ok=False, error=ReplyError.CANCELLED)
    try:
        return _run(models, request, lambda: request.id in cancelled, write)
    except Cancelled:
        return Reply(request.id, ok=False, error=ReplyError.CANCELLED)
    except Exception as error:
        # Stack only: an exception message can quote a path or user text.
        stack = "".join(traceback.format_tb(error.__traceback__))
        print(f"speech_worker.request.failed: {type(error).__name__}\n{stack}", file=sys.stderr)
        return Reply(
            request.id,
            ok=False,
            error=ReplyError.FAILED,
            detail=type(error).__name__,
            fatal=is_fatal(error),
        )


def _run(
    models: Models, request: Request, cancelled: Callable[[], bool], write: Callable[[str], None]
) -> Reply:
    params = request.params
    if request.op == Op.TRANSCRIBE:
        text, diagnostics = models.transcribe(
            Path(params["audio_path"]), params.get("language", "en")
        )
        return Reply(request.id, ok=True, text=text, diagnostics=diagnostics)
    if request.op == Op.SYNTHESIZE:
        diagnostics = models.synthesize(
            Path(params["text_path"]).read_text(encoding="utf-8"),
            Path(params["output_path"]),
            params["speaker"],
            params["instruct"],
            cancelled,
            _segment_sink(request.id, write) if params.get("segments") == SEGMENTS_ON else None,
        )
        return Reply(request.id, ok=True, diagnostics=diagnostics)
    return Reply(request.id, ok=True, diagnostics=models.diagnostics())


def _segment_sink(request_id: int, write: Callable[[str], None]) -> SegmentSink:
    def announce(index: int, text: str, diagnostics: dict[str, float]) -> None:
        # The unit's text rides along for captions: reply text, on the local pipe only.
        segment = Reply(
            request_id,
            ok=True,
            event=Event.SEGMENT,
            segment=index,
            text=text,
            diagnostics=diagnostics,
        )
        write(encode_reply(segment) + "\n")

    return announce
