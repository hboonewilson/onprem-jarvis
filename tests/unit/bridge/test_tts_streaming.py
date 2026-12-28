"""Pipeline temporal contracts, driven by events rather than sleeps or an LLM."""

from __future__ import annotations

import asyncio
import struct
from collections.abc import AsyncIterator

import httpx

from onprem_jarvis.protocol import decode_audio_frame

from .tts_pipeline import run_pipeline


def record(text: str, audio: bytes) -> bytes:
    """Encode the documented speech record format at the fake model boundary."""
    caption = text.encode()
    return struct.pack(">I", len(caption)) + caption + struct.pack(">I", len(audio)) + audio


class GatedAudio(httpx.AsyncByteStream):
    """Hold the second model output until the first has reached the UI sink."""

    def __init__(self, release: asyncio.Event, audio: bytes) -> None:
        self.release, self.audio = release, audio
        self.finished = False
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield record("First sentence.", self.audio)
        await self.release.wait()
        self.finished = True
        yield record("Second sentence.", self.audio) + struct.pack(">I", 0)

    async def aclose(self) -> None:
        self.closed = True


def test_pipeline_first_audio_reaches_ui_while_later_model_output_is_pending(
    reply_ogg: bytes,
) -> None:
    async def scenario() -> None:
        release = asyncio.Event()
        stream = GatedAudio(release, reply_ogg)
        first_seen: list[bool] = []

        def on_frame(frame: str | bytes) -> None:
            if isinstance(frame, bytes) and decode_audio_frame(frame)[0].segment == 0:
                first_seen.append(not stream.finished)
                release.set()

        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
        async with httpx.AsyncClient(transport=transport) as http:
            result = await asyncio.wait_for(
                run_pipeline(http, "First sentence. Second sentence.", on_frame=on_frame), 5
            )
        assert first_seen == [True]
        assert stream.finished and stream.closed
        assert result.captions == ["First sentence.", "Second sentence."]
        result.assert_wire_contract()

    asyncio.run(scenario())


def test_pipeline_corrected_final_answer_overrides_incomplete_agent_deltas(
    reply_ogg: bytes,
) -> None:
    async def scenario() -> None:
        requests: list[httpx.Request] = []

        def speech(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(
                200, content=record("The correct answer is forty two.", reply_ogg) + b"\0" * 4
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(speech)) as http:
            result = await run_pipeline(
                http, "The answer is fort", final_text="The correct answer is forty two."
            )
        assert len(requests) == 1
        assert b"The correct answer is forty two." in requests[0].content
        assert b"The answer is fort" not in requests[0].content
        assert result.final_text == result.captions[0]
        result.assert_wire_contract()

    asyncio.run(scenario())


def test_pipeline_cancellation_closes_pending_speech_stream_without_later_audio(
    reply_ogg: bytes,
) -> None:
    async def scenario() -> None:
        first_ready = asyncio.Event()
        stream = GatedAudio(asyncio.Event(), reply_ogg)

        def on_frame(frame: str | bytes) -> None:
            if isinstance(frame, bytes):
                first_ready.set()

        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
        async with httpx.AsyncClient(transport=transport) as http:
            pending = asyncio.create_task(
                run_pipeline(http, "First sentence. Second sentence.", on_frame=on_frame)
            )
            await asyncio.wait_for(first_ready.wait(), 5)
            pending.cancel()
            result = await asyncio.wait_for(pending, 5)
        assert stream.closed and not stream.finished
        assert result.segments == [reply_ogg]
        assert result.captions == ["First sentence."]

    asyncio.run(scenario())
