"""SpeechClient.synthesize_segments: read the speech service's segment stream."""

from __future__ import annotations

import asyncio
import json
import struct
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from onprem_jarvis.bridge.exceptions import NothingToSpeakError, SynthesisError
from onprem_jarvis.bridge.speech_client import SpeechClient
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.turn_ports import SpeechSegment

TTS_URL = "http://speech.test/v1/audio/speech"
SEGMENTS_URL = f"{TTS_URL}/segments"
END = struct.pack(">I", 0)

Handler = Callable[[httpx.Request], httpx.Response]


def record(audio: bytes, text: str = "Said.") -> bytes:
    words = text.encode()
    return struct.pack(">I", len(words)) + words + struct.pack(">I", len(audio)) + audio


async def in_pieces(body: bytes, size: int) -> AsyncIterator[bytes]:
    for start in range(0, len(body), size):
        yield body[start : start + size]


def make_client(handler: Handler) -> SpeechClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = SpeechHttp(http, client_name="bridge")
    return SpeechClient(transport, stt_url="http://speech.test/stt", tts_url=TTS_URL, voice="Aiden")


def collect(client: SpeechClient, text: str = "One. Two.") -> list[SpeechSegment]:
    async def scenario() -> list[SpeechSegment]:
        return [segment async for segment in client.synthesize_segments(text)]

    return asyncio.run(scenario())


def streaming(body: bytes, *, piece: int = 3, seen: list[httpx.Request] | None = None) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, content=in_pieces(body, piece))

    return handle


def test_segments_are_read_in_order_across_any_chunking() -> None:
    seen: list[httpx.Request] = []
    body = record(b"OggS-one", "One \u2014 first.") + record(b"OggS-two", "Two.") + END

    segments = collect(make_client(streaming(body, seen=seen)))

    assert segments == [
        SpeechSegment(text="One \u2014 first.", audio=b"OggS-one"),
        SpeechSegment(text="Two.", audio=b"OggS-two"),
    ]
    assert str(seen[0].url) == SEGMENTS_URL
    assert json.loads(seen[0].read()) == {"text": "One. Two.", "voice": "Aiden"}


def test_a_stream_without_the_end_record_fails_after_its_segments() -> None:
    client = make_client(streaming(record(b"OggS-one") + record(b"OggS-two")[:-2]))
    seen: list[bytes] = []

    async def scenario() -> None:
        async for segment in client.synthesize_segments("One. Two."):
            seen.append(segment.audio)

    with pytest.raises(SynthesisError, match="part-way"):
        asyncio.run(scenario())
    assert seen == [b"OggS-one"]


def test_nothing_speakable_raises_before_any_segment() -> None:
    error = {"error": {"code": "no_speakable_text", "message": "m", "retryable": False}}
    client = make_client(lambda _: httpx.Response(400, json=error))

    with pytest.raises(NothingToSpeakError):
        collect(client)


@pytest.mark.parametrize("status", [500, 503])
def test_an_error_status_raises_synthesis_error(status: int) -> None:
    client = make_client(lambda _: httpx.Response(status, json={"error": {"code": "x"}}))

    with pytest.raises(SynthesisError, match=str(status)):
        collect(client)


def test_a_service_without_the_segments_route_falls_back_to_one_file() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if str(request.url) == SEGMENTS_URL:
            return httpx.Response(404)
        return httpx.Response(200, content=b"OggS-whole", headers={"content-type": "audio/ogg"})

    assert collect(make_client(handle), "One. Two.") == [
        SpeechSegment(text="One. Two.", audio=b"OggS-whole")
    ]


def test_an_unreachable_service_raises_synthesis_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(SynthesisError, match="unreachable"):
        collect(make_client(handle))


def test_completion_is_logged_with_counts_but_no_text(logs: pytest.LogCaptureFixture) -> None:
    body = record(b"OggS-one") + record(b"OggS-two") + END

    collect(make_client(streaming(body)), "my secret plans")

    [done] = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.speech.synthesized"]
    assert done["segments"] == 2
    assert done["audio_bytes"] == len(b"OggS-one") + len(b"OggS-two")
    assert "secret" not in logs.text


def test_the_segment_stream_carries_the_token_and_this_machine_s_name() -> None:
    seen: list[httpx.Request] = []
    http = httpx.AsyncClient(transport=httpx.MockTransport(streaming(END, seen=seen)))
    transport = SpeechHttp(http, client_name="pi", api_token="speech-tok-abcdef123456")
    client = SpeechClient(
        transport, stt_url="http://speech.test/stt", tts_url=TTS_URL, voice="Aiden"
    )

    collect(client)

    assert seen[0].headers["authorization"] == "Bearer speech-tok-abcdef123456"
    assert seen[0].headers["x-jarvis-client"] == "pi"
