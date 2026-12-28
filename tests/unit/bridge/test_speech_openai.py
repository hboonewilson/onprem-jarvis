"""`SPEECH_CLIENT=openai`: any OpenAI-compatible speech server, against a fake one."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.bridge.config_speech import OpenAISpeechSettings
from onprem_jarvis.bridge.exceptions import NothingToSpeakError, SynthesisError, TranscriptionError
from onprem_jarvis.bridge.speech import SpeechCapabilities
from onprem_jarvis.bridge.speech_http import CLIENT_HEADER, SpeechHttp
from onprem_jarvis.bridge.speech_openai import RESPONSE_FORMAT, OpenAISpeechClient
from onprem_jarvis.bridge.turn_ports import SpeechSegment

BASE = "http://speech.test/v1"
SPEECH_URL = f"{BASE}/audio/speech"
TRANSCRIPTIONS_URL = f"{BASE}/audio/transcriptions"
SETTINGS = OpenAISpeechSettings(
    base_url=BASE, tts_model="kokoro", stt_model="whisper-small", max_spoken_chars=400
)

Handler = Callable[[httpx.Request], httpx.Response]


def speech_server(seen: list[httpx.Request] | None = None) -> Handler:
    """A fake OpenAI-compatible speech server: a transcript, and Ogg per request."""

    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if str(request.url) == TRANSCRIPTIONS_URL:
            return httpx.Response(200, json={"text": "what time is it"})
        said = json.loads(request.read())["input"]
        content = b"OggS-" + said.encode()
        return httpx.Response(200, content=content, headers={"content-type": "audio/ogg"})

    return handle


def make_client(
    handler: Handler,
    settings: OpenAISpeechSettings = SETTINGS,
    *,
    client_name: str = "bridge",
) -> OpenAISpeechClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = SpeechHttp(http, client_name=client_name, api_token=settings.api_key)
    return OpenAISpeechClient(transport, settings, voice="af_heart")


def collect(client: OpenAISpeechClient, text: str) -> list[SpeechSegment]:
    async def scenario() -> list[SpeechSegment]:
        return [segment async for segment in client.synthesize_segments(text)]

    return asyncio.run(scenario())


def test_openai_speech_declares_transcription_and_synthesis() -> None:
    assert make_client(speech_server()).capabilities == SpeechCapabilities(
        transcription=True, synthesis=True
    )


def test_synthesis_sends_model_input_voice_and_opus_to_the_speech_route() -> None:
    seen: list[httpx.Request] = []

    collect(make_client(speech_server(seen)), "It is noon.")

    assert [str(request.url) for request in seen] == [SPEECH_URL]
    assert json.loads(seen[0].read()) == {
        "model": "kokoro",
        "input": "It is noon.",
        "voice": "af_heart",
        "response_format": RESPONSE_FORMAT,
    }


def test_synthesis_speaks_one_sentence_per_request_captioned_with_that_sentence() -> None:
    seen: list[httpx.Request] = []

    segments = collect(make_client(speech_server(seen)), "It is noon. Lunch is ready.")

    assert segments == [
        SpeechSegment(text="It is noon.", audio=b"OggS-It is noon."),
        SpeechSegment(text="Lunch is ready.", audio=b"OggS-Lunch is ready."),
    ]
    assert [json.loads(request.read())["input"] for request in seen] == [
        "It is noon.",
        "Lunch is ready.",
    ]


def test_the_first_segment_arrives_before_the_rest_are_requested() -> None:
    """Early playback: the page can start on sentence one while two renders."""
    seen: list[httpx.Request] = []
    client = make_client(speech_server(seen), SETTINGS)

    async def scenario() -> int:
        async for _segment in client.synthesize_segments("One. Two. Three."):
            return len(seen)
        return 0

    assert asyncio.run(scenario()) == 1


def test_synthesis_strips_screen_only_formatting_before_speaking() -> None:
    seen: list[httpx.Request] = []

    segments = collect(make_client(speech_server(seen)), "Run `make test` in ~/repo now.")

    assert [segment.text for segment in segments] == ["Run make test in now."]


def test_synthesis_speaks_at_most_the_configured_characters() -> None:
    settings = OpenAISpeechSettings(
        base_url=BASE, tts_model="kokoro", stt_model="whisper-small", max_spoken_chars=20
    )

    segments = collect(make_client(speech_server(), settings), "Short one. " + "x" * 50 + ".")

    assert [segment.text for segment in segments] == ["Short one."]


def test_a_reply_with_nothing_speakable_raises_before_any_request() -> None:
    seen: list[httpx.Request] = []

    with pytest.raises(NothingToSpeakError):
        collect(make_client(speech_server(seen)), "```\ncode only\n```")
    assert seen == []


@pytest.mark.parametrize("status", [400, 404, 500])
def test_an_error_status_raises_synthesis_error_naming_it(status: int) -> None:
    client = make_client(lambda _: httpx.Response(status, json={"error": "nope"}))

    with pytest.raises(SynthesisError, match=str(status)):
        collect(client, "It is noon.")


def test_an_unreachable_speech_server_raises_synthesis_error_naming_the_setting() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(SynthesisError, match="SPEECH_OPENAI_BASE_URL"):
        collect(make_client(refuse), "It is noon.")


def test_an_empty_body_is_not_audio_and_raises_synthesis_error() -> None:
    client = make_client(
        lambda _: httpx.Response(200, content=b"", headers={"content-type": "audio/ogg"})
    )

    with pytest.raises(SynthesisError, match="no audio"):
        collect(client, "It is noon.")


def test_a_server_that_does_not_say_audio_is_believed_but_warned_about(
    logs: pytest.LogCaptureFixture,
) -> None:
    client = make_client(
        lambda _: httpx.Response(
            200, content=b"OggS-x", headers={"content-type": "application/octet-stream"}
        )
    )

    assert collect(client, "It is noon.") == [SpeechSegment(text="It is noon.", audio=b"OggS-x")]
    assert "bridge.speech.openai.content_type.unexpected" in logs.messages


def test_synthesis_is_traced_and_logged_with_counts_but_no_words(
    spans: InMemorySpanExporter, logs: pytest.LogCaptureFixture
) -> None:
    collect(make_client(speech_server()), "The vault password is hunter2. Keep it safe.")

    assert "bridge.speech_openai.OpenAISpeechClient.synthesize_segments" in [
        span.name for span in spans.get_finished_spans()
    ]
    [done] = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.speech.synthesized"]
    assert done["segments"] == 2
    assert "hunter2" not in logs.text


def test_transcribe_posts_the_recording_with_the_transcription_model() -> None:
    seen: list[httpx.Request] = []
    client = make_client(speech_server(seen))

    text = asyncio.run(client.transcribe(b"webm-bytes", "audio/webm;codecs=opus"))

    assert text == "what time is it"
    body = seen[0].read()
    assert str(seen[0].url) == TRANSCRIPTIONS_URL
    assert b'name="file"' in body
    assert b"webm-bytes" in body
    assert b'name="model"' in body
    assert b"whisper-small" in body


def test_transcribe_empty_audio_raises_before_calling_the_server() -> None:
    seen: list[httpx.Request] = []

    with pytest.raises(TranscriptionError, match="empty"):
        asyncio.run(make_client(speech_server(seen)).transcribe(b"", "audio/webm"))
    assert seen == []


@pytest.mark.parametrize("status", [401, 500])
def test_a_failed_transcription_raises_transcription_error_naming_the_status(
    status: int,
) -> None:
    client = make_client(lambda _: httpx.Response(status, json={"error": "nope"}))

    with pytest.raises(TranscriptionError, match=str(status)):
        asyncio.run(client.transcribe(b"webm", "audio/webm"))


def test_an_unreachable_server_raises_transcription_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(TranscriptionError, match="unreachable"):
        asyncio.run(make_client(refuse).transcribe(b"webm", "audio/webm"))


def test_a_transcription_body_without_text_raises_transcription_error() -> None:
    client = make_client(lambda _: httpx.Response(200, json={"transcript": "x"}))

    with pytest.raises(TranscriptionError, match="text"):
        asyncio.run(client.transcribe(b"webm", "audio/webm"))


def test_the_api_key_is_sent_as_a_bearer_token_on_both_routes() -> None:
    settings = OpenAISpeechSettings(
        base_url=BASE, tts_model="kokoro", stt_model="whisper-small", api_key="sk-speech"
    )
    seen: list[httpx.Request] = []
    client = make_client(speech_server(seen), settings, client_name="pi")

    asyncio.run(client.transcribe(b"webm", "audio/webm"))
    collect(client, "It is noon.")

    assert [r.headers["authorization"] for r in seen] == ["Bearer sk-speech"] * 2
    assert [r.headers[CLIENT_HEADER] for r in seen] == ["pi"] * 2


def test_a_caller_that_stops_early_leaves_the_rest_unspoken() -> None:
    seen: list[httpx.Request] = []
    client = make_client(speech_server(seen))

    async def scenario() -> None:
        async for _segment in client.synthesize_segments("One. Two. Three."):
            break

    asyncio.run(scenario())

    assert len(seen) == 1
