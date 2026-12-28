"""Tests for the speech service HTTP client, against an in-process stub server."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.bridge.exceptions import NothingToSpeakError, SynthesisError, TranscriptionError
from onprem_jarvis.bridge.speech_client import MAX_SPEECH_INPUT_CHARS, SpeechClient
from onprem_jarvis.bridge.speech_http import CLIENT_HEADER, SpeechHttp

STT_URL = "http://speech.test/v1/audio/transcriptions"
TTS_URL = "http://speech.test/v1/audio/speech"

Handler = Callable[[httpx.Request], httpx.Response]


def make_client(handler: Handler) -> SpeechClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = SpeechHttp(http, client_name="bridge")
    return SpeechClient(transport, stt_url=STT_URL, tts_url=TTS_URL, voice="Aiden")


def stub_speech_service(reply_ogg: bytes, seen: list[httpx.Request]) -> Handler:
    """A stub of the speech service: fixed transcript, fixture Ogg for TTS."""

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url == STT_URL:
            return httpx.Response(200, json={"text": "turn the lights off"})
        return httpx.Response(200, content=reply_ogg, headers={"content-type": "audio/ogg"})

    return handle


def test_transcribe_posts_multipart_audio_and_returns_text(reply_ogg: bytes) -> None:
    seen: list[httpx.Request] = []
    client = make_client(stub_speech_service(reply_ogg, seen))

    text = asyncio.run(client.transcribe(b"webm-bytes", "audio/webm;codecs=opus"))

    assert text == "turn the lights off"
    body = seen[0].read()
    assert seen[0].method == "POST"
    assert b'name="file"' in body
    assert b"webm-bytes" in body
    assert b"Content-Type: audio/webm;codecs=opus" in body


def test_transcribe_traced_and_logged_without_text(
    reply_ogg: bytes, spans: InMemorySpanExporter, logs: pytest.LogCaptureFixture
) -> None:
    client = make_client(stub_speech_service(reply_ogg, []))

    asyncio.run(client.transcribe(b"abc", "audio/mp4"))

    assert "bridge.speech_client.SpeechClient.transcribe" in [
        s.name for s in spans.get_finished_spans()
    ]
    assert "bridge.speech.transcribed" in logs.messages
    assert "lights" not in logs.text


def test_synthesize_posts_text_and_voice_returns_ogg(reply_ogg: bytes) -> None:
    seen: list[httpx.Request] = []
    client = make_client(stub_speech_service(reply_ogg, seen))

    audio = asyncio.run(client.synthesize("Hello there."))

    assert audio == reply_ogg
    assert audio.startswith(b"OggS")
    assert json.loads(seen[0].read()) == {"text": "Hello there.", "voice": "Aiden"}


@pytest.mark.parametrize("status", [400, 500, 503])
def test_transcribe_error_status_raises_transcription_error(status: int) -> None:
    client = make_client(lambda _: httpx.Response(status, json={"error": "x"}))

    with pytest.raises(TranscriptionError, match=str(status)):
        asyncio.run(client.transcribe(b"a", "audio/webm"))


def test_transcribe_unreachable_raises_transcription_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(TranscriptionError, match="unreachable"):
        asyncio.run(make_client(refuse).transcribe(b"a", "audio/webm"))


def test_transcribe_malformed_body_raises_transcription_error() -> None:
    client = make_client(lambda _: httpx.Response(200, json={"transcript": "x"}))

    with pytest.raises(TranscriptionError, match="text"):
        asyncio.run(client.transcribe(b"a", "audio/webm"))


def test_transcribe_empty_audio_raises_before_calling_service() -> None:
    seen: list[httpx.Request] = []
    client = make_client(stub_speech_service(b"", seen))

    with pytest.raises(TranscriptionError, match="empty"):
        asyncio.run(client.transcribe(b"", "audio/webm"))
    assert seen == []


def test_synthesize_error_status_raises_synthesis_error() -> None:
    client = make_client(lambda _: httpx.Response(503, json={"error": "busy"}))

    with pytest.raises(SynthesisError, match="503"):
        asyncio.run(client.synthesize("hi"))


def test_synthesize_unreachable_raises_synthesis_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(SynthesisError, match="unreachable"):
        asyncio.run(make_client(refuse).synthesize("hi"))


@pytest.mark.parametrize(
    ("content", "content_type"), [(b"", "audio/ogg"), (b"{}", "application/json")]
)
def test_synthesize_non_audio_response_raises_synthesis_error(
    content: bytes, content_type: str
) -> None:
    client = make_client(
        lambda _: httpx.Response(200, content=content, headers={"content-type": content_type})
    )

    with pytest.raises(SynthesisError, match="audio"):
        asyncio.run(client.synthesize("hi"))


def _speech_error(status: int, code: str) -> Handler:
    body = {"error": {"code": code, "message": "x", "retryable": False}}
    return lambda _: httpx.Response(status, json=body)


def test_synthesize_nothing_speakable_raises_nothing_to_speak() -> None:
    client = make_client(_speech_error(400, "no_speakable_text"))

    with pytest.raises(NothingToSpeakError):
        asyncio.run(client.synthesize("```code only```"))


def test_nothing_to_speak_is_not_a_synthesis_failure() -> None:
    assert not issubclass(NothingToSpeakError, SynthesisError)


def test_synthesize_other_400_is_a_synthesis_error() -> None:
    client = make_client(_speech_error(400, "invalid_voice"))

    with pytest.raises(SynthesisError, match="400"):
        asyncio.run(client.synthesize("hi"))


def test_synthesize_400_without_json_is_a_synthesis_error() -> None:
    client = make_client(lambda _: httpx.Response(400, text="bad"))

    with pytest.raises(SynthesisError, match="400"):
        asyncio.run(client.synthesize("hi"))


def test_synthesize_sends_at_most_the_service_input_limit(reply_ogg: bytes) -> None:
    seen: list[httpx.Request] = []
    client = make_client(stub_speech_service(reply_ogg, seen))

    asyncio.run(client.synthesize("word " * MAX_SPEECH_INPUT_CHARS))

    assert len(json.loads(seen[0].read())["text"]) == MAX_SPEECH_INPUT_CHARS


TOKEN = "speech-tok-abcdef123456"


def authed_client(handler: Handler) -> SpeechClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = SpeechHttp(http, client_name="pi", api_token=TOKEN)
    return SpeechClient(transport, stt_url=STT_URL, tts_url=TTS_URL, voice="Aiden")


def test_a_configured_token_is_sent_on_both_routes(reply_ogg: bytes) -> None:
    seen: list[httpx.Request] = []
    client = authed_client(stub_speech_service(reply_ogg, seen))

    asyncio.run(client.transcribe(b"webm-bytes", "audio/webm"))
    asyncio.run(client.synthesize("Hello there."))

    assert [r.headers["authorization"] for r in seen] == [f"Bearer {TOKEN}"] * 2


def test_this_machine_names_itself_on_every_request(reply_ogg: bytes) -> None:
    seen: list[httpx.Request] = []
    client = authed_client(stub_speech_service(reply_ogg, seen))

    asyncio.run(client.transcribe(b"webm-bytes", "audio/webm"))
    asyncio.run(client.synthesize("Hello there."))

    assert [r.headers[CLIENT_HEADER] for r in seen] == ["pi", "pi"]


def test_without_a_token_no_authorization_header_is_sent(reply_ogg: bytes) -> None:
    seen: list[httpx.Request] = []
    client = make_client(stub_speech_service(reply_ogg, seen))

    asyncio.run(client.synthesize("Hello there."))

    assert "authorization" not in seen[0].headers
    assert seen[0].headers[CLIENT_HEADER] == "bridge"


def test_speech_requests_share_turn_identity_but_have_distinct_request_ids(
    reply_ogg: bytes,
) -> None:
    from onprem_jarvis.core.correlation import CORRELATION_HEADER, REQUEST_HEADER, correlation_scope

    seen: list[httpx.Request] = []
    client = make_client(stub_speech_service(reply_ogg, seen))

    async def run() -> None:
        with correlation_scope("a" * 32):
            await client.transcribe(b"audio", "audio/ogg")
            await client.synthesize("Hello.")

    asyncio.run(run())
    assert [r.headers[CORRELATION_HEADER] for r in seen] == ["a" * 32] * 2
    assert len({r.headers[REQUEST_HEADER] for r in seen}) == 2
    assert all("traceparent" in r.headers for r in seen)
