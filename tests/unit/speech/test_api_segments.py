"""`POST /v1/audio/speech/segments`: each unit's Ogg file, streamed as it is rendered."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from onprem_jarvis.speech.api import SEGMENTS_MEDIA_TYPE
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.exceptions import EngineFailedError, GpuBusyError
from onprem_jarvis.speech.segments import END_RECORD, frame_segment

from .conftest import FakeEngine

ROUTE = "/v1/audio/speech/segments"


def test_segments_stream_framed_and_end_with_the_end_record(client: TestClient) -> None:
    response = client.post(ROUTE, json={"text": "One. Two."})

    assert response.status_code == 200
    assert response.headers["content-type"] == SEGMENTS_MEDIA_TYPE
    one, two = Segment(b"OggS-one", "One."), Segment(b"OggS-two", "Two.")
    assert response.content == frame_segment(one) + frame_segment(two) + END_RECORD


def test_segments_text_is_shaped_and_capped_before_synthesis(
    client: TestClient, engine: FakeEngine, config: SpeechConfig
) -> None:
    long_reply = "**Sure.** " + "This sentence keeps going on. " * 40

    client.post(ROUTE, json={"text": long_reply, "voice": "Ryan"})

    [(spoken, voice)] = engine.synthesized
    assert "**" not in spoken
    assert len(spoken) <= config.max_spoken_chars
    assert voice == "Ryan"


def test_segments_with_unknown_voice_return_400_without_synthesizing(
    client: TestClient, engine: FakeEngine
) -> None:
    response = client.post(ROUTE, json={"text": "Hi.", "voice": "alloy"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_voice"
    assert engine.synthesized == []


def test_segments_with_nothing_speakable_return_400(client: TestClient) -> None:
    response = client.post(ROUTE, json={"text": "```\ncode only\n```"})

    assert response.json()["error"]["code"] == "no_speakable_text"


def test_an_error_before_the_first_segment_is_a_normal_error_response(
    client: TestClient, engine: FakeEngine
) -> None:
    engine.error = GpuBusyError("busy")

    response = client.post(ROUTE, json={"text": "Hi."})

    assert response.status_code == 503
    assert response.json()["error"] == {"code": "gpu_busy", "message": "busy", "retryable": True}


def test_an_engine_that_delivers_nothing_is_a_failure(
    client: TestClient, engine: FakeEngine
) -> None:
    engine.segments = []

    response = client.post(ROUTE, json={"text": "Hi."})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "engine_failed"


def test_an_error_after_a_segment_ends_the_stream_without_the_end_record(
    client: TestClient, engine: FakeEngine, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine.segments = [Segment(b"OggS-one", "One.")]
    engine.segment_error = EngineFailedError("worker died")

    response = client.post(ROUTE, json={"text": "my secret plans. More."})

    assert response.status_code == 200
    assert response.content == frame_segment(Segment(b"OggS-one", "One."))
    [failed] = [
        r.__dict__ for r in speech_logs.records if r.getMessage() == "speech.segments.failed"
    ]
    assert failed["error_type"] == "EngineFailedError"
    assert failed["segments"] == 1
    assert "secret" not in speech_logs.text
