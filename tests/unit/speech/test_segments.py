"""Streaming segments from a blocking engine call, and their wire framing."""

from __future__ import annotations

import asyncio
import struct
import threading
from collections.abc import Callable

import pytest

from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.exceptions import EngineFailedError, SpeechCancelledError
from onprem_jarvis.speech.segments import END_RECORD, _abandon, frame_segment, stream_segments

Work = Callable[[Callable[[bytes], None], threading.Event], None]


async def stays() -> bool:
    return False


async def collect(work: Work) -> list[bytes]:
    return [segment async for segment in stream_segments(work, stays, poll_s=0.01)]


def test_frame_segment_is_its_text_then_its_audio_each_length_prefixed() -> None:
    framed = frame_segment(Segment(b"OggS", "Hi \u2014 there."))

    text = "Hi \u2014 there.".encode()
    assert framed == struct.pack(">I", len(text)) + text + struct.pack(">I", 4) + b"OggS"


def test_end_record_is_a_zero_length_frame() -> None:
    assert END_RECORD == b"\x00\x00\x00\x00"


@pytest.mark.parametrize("segment", [Segment(b"", "Hi."), Segment(b"OggS", "")])
def test_frame_segment_refuses_empty_audio_or_text(segment: Segment) -> None:
    with pytest.raises(ValueError, match="empty"):
        frame_segment(segment)


def test_segments_are_yielded_in_order() -> None:
    def work(on_segment: Callable[[bytes], None], cancel: threading.Event) -> None:
        for segment in (b"one", b"two", b"three"):
            on_segment(segment)

    assert asyncio.run(collect(work)) == [b"one", b"two", b"three"]


def test_a_segment_is_yielded_before_the_work_finishes() -> None:
    consumed = threading.Event()

    def work(on_segment: Callable[[bytes], None], cancel: threading.Event) -> None:
        on_segment(b"first")
        assert consumed.wait(timeout=5), "the first segment was not yielded while work ran"
        on_segment(b"second")

    async def scenario() -> list[bytes]:
        seen = []
        async for segment in stream_segments(work, stays, poll_s=0.01):
            seen.append(segment)
            consumed.set()
        return seen

    assert asyncio.run(scenario()) == [b"first", b"second"]


def test_a_failure_after_segments_raises_once_they_are_yielded() -> None:
    def work(on_segment: Callable[[bytes], None], cancel: threading.Event) -> None:
        on_segment(b"one")
        raise EngineFailedError("worker died")

    seen: list[bytes] = []

    async def scenario() -> None:
        async for segment in stream_segments(work, stays, poll_s=0.01):
            seen.append(segment)

    with pytest.raises(EngineFailedError):
        asyncio.run(scenario())
    assert seen == [b"one"]


def test_closing_the_stream_early_cancels_the_work() -> None:
    cancelled = threading.Event()

    def work(on_segment: Callable[[bytes], None], cancel: threading.Event) -> None:
        on_segment(b"one")
        if cancel.wait(timeout=5):
            cancelled.set()
            raise SpeechCancelledError("stopped")

    async def scenario() -> None:
        stream = stream_segments(work, stays, poll_s=0.01)
        assert await anext(stream) == b"one"
        await stream.aclose()

    asyncio.run(scenario())
    assert cancelled.is_set()


def test_a_normal_cancel_on_early_close_logs_nothing(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    def work(on_segment: Callable[[bytes], None], cancel: threading.Event) -> None:
        on_segment(b"one")
        cancel.wait(timeout=5)
        raise SpeechCancelledError("stopped")

    async def scenario() -> None:
        stream = stream_segments(work, stays, poll_s=0.01)
        assert await anext(stream) == b"one"
        await stream.aclose()

    asyncio.run(scenario())

    assert "speech.segments.abandoned.failed" not in speech_logs.messages


def test_a_render_failing_as_it_is_abandoned_is_logged_not_raised(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    """The race the stream cannot reach on purpose: the work fails just as it is cancelled."""

    async def failed() -> None:
        raise EngineFailedError("the worker died on the way out")

    async def scenario() -> None:
        task = asyncio.ensure_future(failed())
        await asyncio.wait({task})
        await _abandon(task)

    asyncio.run(scenario())

    [record] = [
        r for r in speech_logs.records if r.getMessage() == "speech.segments.abandoned.failed"
    ]
    assert record.error == "EngineFailedError"  # type: ignore[attr-defined]
