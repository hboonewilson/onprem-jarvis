"""Reusable scripted-agent to browser-wire harness, with real HTTP speech clients.

Use an ASGI transport for deterministic component checks or a normal HTTP client
for the running voice model. Neither path constructs or contacts an LLM backend.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from onprem_jarvis.bridge.agent import ReplyDelta, ReplyFinal
from onprem_jarvis.bridge.brief import Briefing
from onprem_jarvis.bridge.last_reply import LastReply
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.speech_client import SpeechClient
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.turn import TurnController
from onprem_jarvis.bridge.turn_audience import TurnAudience
from onprem_jarvis.bridge.turn_record import TurnRecorder
from onprem_jarvis.bridge.turn_steps import TurnSteps
from onprem_jarvis.bridge.voice_sessions import VoiceSessions
from onprem_jarvis.protocol import (
    AudioHeader,
    TurnBegin,
    TurnBeginPayload,
    TurnMode,
    decode_audio_frame,
)

from .fake_turn_deps import FakeAgent, RecordingSink


class _Fragments(httpx.AsyncByteStream):
    def __init__(self, body: bytes, size: int) -> None:
        self.body, self.size = body, size

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for offset in range(0, len(self.body), self.size):
            yield self.body[offset : offset + self.size]


class FragmentedTransport(httpx.AsyncBaseTransport):
    """Refragment an in-memory API response to exercise the real record parser.

    ASGITransport buffers the response; this checks byte boundaries, not real
    concurrent delivery timing. Streaming concurrency has separate unit tests.
    """

    def __init__(self, upstream: httpx.AsyncBaseTransport, size: int) -> None:
        self.upstream, self.size = upstream, size

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Call the speech API, then return its response in fixed-size fragments."""
        response = await self.upstream.handle_async_request(request)
        body = await response.aread()
        await response.aclose()
        return httpx.Response(
            response.status_code, headers=response.headers, stream=_Fragments(body, self.size)
        )

    async def aclose(self) -> None:
        """Close the wrapped transport."""
        await self.upstream.aclose()


class _TimedSink(RecordingSink):
    def __init__(self, on_frame: Callable[[str | bytes], None], clock: Callable[[], float]) -> None:
        super().__init__()
        self.on_frame = on_frame
        self.clock = clock
        self.started = clock()
        self.arrivals: list[float] = []

    async def send(self, frame: str | bytes) -> None:
        await super().send(frame)
        self.arrivals.append(self.clock() - self.started)
        self.on_frame(frame)


@dataclass
class PipelineResult:
    """Browser-bound frames and local arrival offsets from one scripted turn."""

    frames: list[str | bytes]
    arrivals: list[float]
    turn: str = "tts-test"

    @property
    def control(self) -> list[dict[str, Any]]:
        """Decoded browser control messages."""
        return [json.loads(frame) for frame in self.frames if isinstance(frame, str)]

    @property
    def final_text(self) -> str:
        """The authoritative written answer delivered to the browser."""
        text = next(m["payload"]["text"] for m in self.control if m["type"] == "reply.final")
        assert isinstance(text, str)
        return text

    @property
    def captions(self) -> list[str]:
        """Spoken segment captions in delivery order."""
        return [m["payload"]["text"] for m in self.control if m["type"] == "reply.segment"]

    @property
    def errors(self) -> list[str]:
        """Protocol error codes delivered to the browser."""
        return [m["payload"]["code"] for m in self.control if m["type"] == "error"]

    @property
    def audio_headers(self) -> list[AudioHeader]:
        """Audio chunk headers, including the terminal frame."""
        return [decode_audio_frame(frame)[0] for frame in self.frames if isinstance(frame, bytes)]

    @property
    def segments(self) -> list[bytes]:
        """Reassembled complete audio files in wire order."""
        segments: list[bytes] = []
        parts: list[bytes] = []
        for frame in self.frames:
            if isinstance(frame, str):
                continue
            header, payload = decode_audio_frame(frame)
            if not header.final:
                parts.append(payload)
            if header.segment_final:
                segments.append(b"".join(parts))
                parts = []
        return segments

    @property
    def segment_arrivals(self) -> list[float]:
        """Time when each complete segment became available at the bridge sink."""
        return [
            arrival
            for frame, arrival in zip(self.frames, self.arrivals, strict=True)
            if isinstance(frame, bytes) and decode_audio_frame(frame)[0].segment_final
        ]

    def assert_wire_contract(self) -> None:
        """Check ordering, complete segments, captions, and the final empty frame."""
        headers = self.audio_headers
        assert headers and headers[-1].final
        assert [h.seq for h in headers] == list(range(len(headers)))
        assert all(h.turn == self.turn for h in headers)
        assert sum(h.final for h in headers) == 1
        assert len(self.captions) == len(self.segments)
        segment = -1
        completed = 0
        final_seen = False
        for frame in self.frames:
            if isinstance(frame, str):
                message = json.loads(frame)
                if message["type"] == "reply.final":
                    final_seen = True
                if message["type"] == "reply.segment":
                    segment += 1
                    assert message["payload"]["segment"] == segment == completed
                continue
            header, payload = decode_audio_frame(frame)
            assert final_seen
            if header.final:
                assert not payload and completed == len(self.segments)
            else:
                assert header.segment == segment and payload
                completed += int(header.segment_final)


async def run_pipeline(
    http: httpx.AsyncClient,
    text: str,
    *,
    delta_chars: int = 7,
    url: str = "http://speech",
    token: str = "",
    final_text: str | None = None,
    turn: str = "tts-test",
    clock: Callable[[], float] = time.monotonic,
    on_frame: Callable[[str | bytes], None] = lambda frame: None,
) -> PipelineResult:
    """Stream scripted agent deltas through production turn, speech and wire code.

    The injected client chooses in-memory speech or the live service. It remains
    owned by the caller. No LLM adapter or gateway is constructed.
    """
    events = [ReplyDelta(text[i : i + delta_chars]) for i in range(0, len(text), delta_chars)]
    agent = FakeAgent([*events, ReplyFinal(text if final_text is None else final_text)])
    speech = SpeechClient(
        SpeechHttp(http, client_name="tts-regression", api_token=token),
        stt_url=url.rstrip("/") + "/v1/audio/transcriptions",
        tts_url=url.rstrip("/") + "/v1/audio/speech",
        voice="Aiden",
    )
    audience = TurnAudience(Redactor(), TurnRecorder(), LastReply())
    sessions = VoiceSessions("tts-regression", None)
    steps = TurnSteps(agent, speech, audience, Redactor(), sessions=sessions, briefing=Briefing())
    turns = TurnController(steps, audience, sessions=sessions)
    sink = _TimedSink(on_frame, clock)
    await audience.join(sink, _ignore_record)
    message = TurnBegin(
        turn=turn, payload=TurnBeginPayload(mode=TurnMode.TEXT, text="Scripted TTS test")
    )
    await turns.begin(message)
    try:
        await turns.wait()
    finally:
        await turns.abort(turn)
    return PipelineResult(sink.frames, sink.arrivals, turn)


async def _ignore_record(record: object) -> None:
    return None
