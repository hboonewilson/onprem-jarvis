"""The wire contract `SPEECH_CLIENT=jarvis` must keep, before and after slice 3.

This project's own speech service is in production use, so its requests are
pinned here: the routes, the body keys and the order they are tried in. The
OpenAI-compatible mode (`speech_openai`) sends a different body on purpose;
these tests fail if the two are ever unified by accident.
"""

from __future__ import annotations

import asyncio
import json
import struct
from collections.abc import Callable

import httpx

from onprem_jarvis.bridge.speech_client import SpeechClient
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.turn_ports import SpeechSegment

STT_URL = "http://speech.test/v1/audio/transcriptions"
TTS_URL = "http://speech.test/v1/audio/speech"
SEGMENTS_URL = f"{TTS_URL}/segments"
END = struct.pack(">I", 0)
#: Keys an OpenAI-compatible speech service wants, which this one must not be sent.
OPENAI_KEYS = frozenset({"model", "input", "response_format"})

Handler = Callable[[httpx.Request], httpx.Response]


def make_client(handler: Handler) -> SpeechClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SpeechClient(
        SpeechHttp(http, client_name="bridge"), stt_url=STT_URL, tts_url=TTS_URL, voice="Aiden"
    )


def segment_record(text: str, audio: bytes) -> bytes:
    words = text.encode()
    return struct.pack(">I", len(words)) + words + struct.pack(">I", len(audio)) + audio


def speech_service(seen: list[httpx.Request]) -> Handler:
    """This project's speech service: a segment stream, a transcript, one Ogg file."""

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == SEGMENTS_URL:
            return httpx.Response(200, content=segment_record("One.", b"OggS-one") + END)
        if str(request.url) == STT_URL:
            return httpx.Response(200, json={"text": "hello"})
        return httpx.Response(200, content=b"OggS-all", headers={"content-type": "audio/ogg"})

    return handle


def collect(client: SpeechClient, text: str) -> list[SpeechSegment]:
    async def scenario() -> list[SpeechSegment]:
        return [segment async for segment in client.synthesize_segments(text)]

    return asyncio.run(scenario())


def test_jarvis_synthesis_sends_text_and_voice_and_no_openai_fields() -> None:
    seen: list[httpx.Request] = []

    collect(make_client(speech_service(seen)), "One. Two.")

    body = json.loads(seen[0].read())
    assert body == {"text": "One. Two.", "voice": "Aiden"}
    assert OPENAI_KEYS.isdisjoint(body)


def test_jarvis_speaks_the_whole_reply_in_one_request_to_the_segments_route() -> None:
    seen: list[httpx.Request] = []

    segments = collect(make_client(speech_service(seen)), "One. Two. Three.")

    # The service, not the bridge, splits a jarvis reply into spoken units.
    assert [str(request.url) for request in seen] == [SEGMENTS_URL]
    assert segments == [SpeechSegment(text="One.", audio=b"OggS-one")]


def test_jarvis_transcription_posts_the_file_without_a_model() -> None:
    seen: list[httpx.Request] = []
    client = make_client(speech_service(seen))

    assert asyncio.run(client.transcribe(b"webm", "audio/webm")) == "hello"
    body = seen[0].read()
    assert str(seen[0].url) == STT_URL
    assert b'name="file"' in body
    assert b'name="model"' not in body
