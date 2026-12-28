"""Stream a reply's segments from a blocking engine call, and frame them for HTTP.

`POST /v1/audio/speech/segments` returns each segment, its text and a
complete Ogg/Opus file, as soon as the engine delivers it:

```text
| uint32 BE text length | UTF-8 text | uint32 BE audio length | Ogg/Opus | ... | 0x00000000 |
```

A zero text length ends a stream that finished. A stream that stops
without it failed part-way; the service logs why. See
`docs/design/design-speech-http-api.md`.
"""

from __future__ import annotations

import asyncio
import struct
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Final, TypeVar

from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.speech.cancellation import POLL_S, run_cancellable
from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.exceptions import SpeechCancelledError, SpeechError

logger = get_logger(__name__)

_LENGTH: Final = struct.Struct(">I")
#: Ends a stream that finished; a reader treats its absence as a failure.
END_RECORD: Final = _LENGTH.pack(0)

T = TypeVar("T")

#: Blocking engine work: delivers each item to its callback, honours cancel.
SegmentWork = Callable[[Callable[[T], None], threading.Event], None]


def frame_segment(segment: Segment) -> bytes:
    """One segment as a record: its text, then its audio, each length-prefixed.

    Raises:
        ValueError: The text or the audio is empty; an empty text would read as
            the end record.
    """
    if not segment.text or not segment.audio:
        raise ValueError(
            "A segment needs text and audio; an empty text marks the end of the stream."
        )
    text = segment.text.encode("utf-8")
    return _LENGTH.pack(len(text)) + text + _LENGTH.pack(len(segment.audio)) + segment.audio


async def stream_segments(
    work: SegmentWork[T],
    is_disconnected: Callable[[], Awaitable[bool]],
    *,
    poll_s: float = POLL_S,
) -> AsyncIterator[T]:
    """Run `work` in a thread and yield each segment as it delivers it.

    Closing the stream early (the client left) cancels the work.

    Raises:
        Whatever `work` raises, after the segments it delivered first.
    """
    loop = asyncio.get_running_loop()
    segments: asyncio.Queue[T] = asyncio.Queue()

    def deliver(segment: T) -> None:
        loop.call_soon_threadsafe(segments.put_nowait, segment)

    def render(cancel: threading.Event) -> None:
        work(deliver, cancel)

    task = asyncio.ensure_future(run_cancellable(render, is_disconnected, poll_s=poll_s))
    try:
        while not task.done() or not segments.empty():
            if not segments.empty():
                yield segments.get_nowait()
                continue
            getter = asyncio.ensure_future(segments.get())
            await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
            if getter.done():
                yield getter.result()
            else:
                getter.cancel()
        await task
    finally:
        if not task.done():
            task.cancel()
            await _abandon(task)


async def framed(first: Segment, rest: AsyncIterator[Segment]) -> AsyncIterator[bytes]:
    """Frame `first` and each later segment, then the end record.

    A `SpeechError` part-way is logged and ends the stream without the end
    record: the response has already started, so its status cannot change.
    """
    sent = 1
    yield frame_segment(first)
    try:
        async for segment in rest:
            yield frame_segment(segment)
            sent += 1
    except SpeechError as error:
        logger.warning(
            "speech.segments.failed",
            extra=log_fields(segments=sent, error_type=type(error).__name__),
        )
        return
    yield END_RECORD


async def _abandon(task: asyncio.Task[None]) -> None:
    """Wait for a cancelled render to stop; a failure on the way out is logged, not raised.

    The caller is already leaving, by an exception or a closed stream, so a
    second error must not replace the first; but it must not vanish either.
    Usually the render ends cancelled; it fails only if it was failing as the
    cancel arrived.
    """
    try:
        await task
    except (asyncio.CancelledError, SpeechCancelledError):
        pass  # the stop that was asked for
    except Exception as error:
        logger.warning(
            "speech.segments.abandoned.failed", extra=log_fields(error=type(error).__name__)
        )
