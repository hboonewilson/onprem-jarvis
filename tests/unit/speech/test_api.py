"""Tests for `onprem_jarvis.speech.api`."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.speech.api import MAX_INPUT_CHARS, MAX_JSON_BODY_BYTES, create_app
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.exceptions import (
    EngineFailedError,
    EngineTimeoutError,
    GpuBusyError,
    SpeechCancelledError,
    SpeechError,
)
from onprem_jarvis.speech.readiness import ReadinessProbe
from onprem_jarvis.speech.runner import SubprocessScriptRunner

from .conftest import OGG, FakeEngine

SECRET = "my bank PIN is 4321"


def _upload(client: TestClient, audio: bytes = b"OggS-audio", mime: str = "audio/ogg") -> object:
    return client.post("/v1/audio/transcriptions", files={"file": ("clip.ogg", audio, mime)})


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_with_all_checks_passing_returns_200(client: TestClient) -> None:
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"ready": True, "checks": {"asset": True}}


def test_ready_with_a_failing_check_returns_503(client: TestClient, ready_path: Path) -> None:
    ready_path.unlink()

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"ready": False, "checks": {"asset": False}}


def test_transcriptions_returns_text_from_the_engine(
    client: TestClient, engine: FakeEngine
) -> None:
    response = client.post(
        "/v1/audio/transcriptions",
        files={"file": ("clip.webm", b"audio-bytes", "audio/webm;codecs=opus")},
        data={"model": "whisper-1"},
    )

    assert response.status_code == 200
    assert response.json() == {"text": "hello there"}
    assert engine.transcribed == [(b"audio-bytes", "audio/webm;codecs=opus")]


def test_transcriptions_over_the_upload_limit_returns_413_without_transcribing(
    tmp_path: Path, engine: FakeEngine, ready_path: Path
) -> None:
    config = SpeechConfig.from_env(
        {"SPEECH_VOICE_MODELS_DIR": str(tmp_path), "SPEECH_MAX_UPLOAD_BYTES": "4"}
    )
    client = TestClient(create_app(config, engine, ReadinessProbe({})))

    response = client.post("/v1/audio/transcriptions", files={"file": ("a.ogg", b"12345")})

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "audio_too_large"
    assert engine.transcribed == []


def test_transcriptions_declaring_too_large_a_body_is_refused_without_buffering(
    tmp_path: Path, engine: FakeEngine, ready_path: Path
) -> None:
    """413 on Content-Length, so a big upload is never written to a temp file."""
    config = SpeechConfig.from_env(
        {"SPEECH_VOICE_MODELS_DIR": str(tmp_path), "SPEECH_MAX_UPLOAD_BYTES": "1024"}
    )
    client = TestClient(create_app(config, engine, ReadinessProbe({})))

    response = client.post("/v1/audio/transcriptions", files={"file": ("a.ogg", b"x" * 20_000)})

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert engine.transcribed == []


def test_speech_declaring_too_large_a_json_body_is_refused_without_buffering(
    client: TestClient, engine: FakeEngine
) -> None:
    response = client.post("/v1/audio/speech", json={"text": "x" * (MAX_JSON_BODY_BYTES + 1)})

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert engine.synthesized == []


def test_speech_segments_declaring_too_large_a_json_body_is_refused(client: TestClient) -> None:
    body = {"text": "x" * (MAX_JSON_BODY_BYTES + 1)}

    response = client.post("/v1/audio/speech/segments", json=body)

    assert response.status_code == 413


def test_a_chunked_upload_over_the_limit_is_still_caught_after_buffering(
    tmp_path: Path, engine: FakeEngine, ready_path: Path
) -> None:
    """No Content-Length to pre-check, so the post-buffer check must still hold."""
    config = SpeechConfig.from_env(
        {"SPEECH_VOICE_MODELS_DIR": str(tmp_path), "SPEECH_MAX_UPLOAD_BYTES": "4"}
    )
    client = TestClient(create_app(config, engine, ReadinessProbe({})))
    body = (
        b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.ogg"\r\n\r\n'
        b"12345\r\n--b--\r\n"
    )

    response = client.post(
        "/v1/audio/transcriptions",
        content=iter([body]),
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "audio_too_large"
    assert engine.transcribed == []


def test_transcriptions_without_a_file_returns_422_invalid_request(client: TestClient) -> None:
    response = client.post("/v1/audio/transcriptions", data={"model": "whisper-1"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_speech_returns_ogg_audio(client: TestClient) -> None:
    response = client.post("/v1/audio/speech", json={"text": "Hello.", "voice": "Ryan"})

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/ogg"
    assert response.content == OGG


def test_speech_without_voice_uses_the_default(client: TestClient, engine: FakeEngine) -> None:
    client.post("/v1/audio/speech", json={"text": "Hello."})

    assert engine.synthesized == [("Hello.", "Aiden")]


def test_speech_accepts_openai_input_field(client: TestClient, engine: FakeEngine) -> None:
    response = client.post(
        "/v1/audio/speech", json={"model": "tts-1", "input": "Hello.", "voice": "Aiden"}
    )

    assert response.status_code == 200
    assert engine.synthesized == [("Hello.", "Aiden")]


def test_speech_shapes_text_before_synthesis(client: TestClient, engine: FakeEngine) -> None:
    client.post("/v1/audio/speech", json={"text": "## Done\nSee `make test`."})

    assert engine.synthesized == [("Done. See make test.", "Aiden")]


def test_speech_caps_spoken_length(
    client: TestClient, engine: FakeEngine, config: SpeechConfig
) -> None:
    client.post("/v1/audio/speech", json={"text": "Short sentence. " * 50})

    spoken, _ = engine.synthesized[0]
    assert len(spoken) <= config.max_spoken_chars


def test_speech_with_unknown_voice_returns_400_without_synthesizing(
    client: TestClient, engine: FakeEngine
) -> None:
    response = client.post("/v1/audio/speech", json={"text": "Hi.", "voice": "alloy"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_voice"
    assert "Aiden" in response.json()["error"]["message"]
    assert engine.synthesized == []


def test_speech_with_nothing_speakable_returns_400(client: TestClient, engine: FakeEngine) -> None:
    response = client.post("/v1/audio/speech", json={"text": "```\ncode\n```"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "no_speakable_text"
    assert engine.synthesized == []


def test_speech_long_reply_is_shortened_and_spoken(
    engine: FakeEngine, client: TestClient, config: SpeechConfig
) -> None:
    """An agent reply far past OpenAI's 4096-char limit is still spoken, capped."""
    reply = "This sentence is part of a very long answer. " * 200

    response = client.post("/v1/audio/speech", json={"text": reply})

    assert response.status_code == 200
    ((spoken, _voice),) = engine.synthesized
    assert 0 < len(spoken) <= config.max_spoken_chars


def test_speech_input_limit_covers_long_agent_replies() -> None:
    assert MAX_INPUT_CHARS >= 64 * 1024


def test_speech_over_input_limit_returns_422_without_echoing_the_text(
    client: TestClient,
) -> None:
    response = client.post("/v1/audio/speech", json={"text": SECRET + "x" * MAX_INPUT_CHARS})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert SECRET not in response.text


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (GpuBusyError("busy"), 503, "gpu_busy"),
        (EngineTimeoutError("slow"), 504, "engine_timeout"),
        (EngineFailedError("broke"), 502, "engine_failed"),
    ],
)
def test_engine_errors_map_to_retryable_structured_responses(
    client: TestClient, engine: FakeEngine, error: SpeechError, status: int, code: str
) -> None:
    engine.error = error

    response = client.post("/v1/audio/speech", json={"text": "Hello."})

    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": str(error), "retryable": True}}


def test_a_cold_engine_failure_returns_502_without_any_path_in_the_body(
    client: TestClient, engine: FakeEngine
) -> None:
    """The 502 body is sent to another machine; a script's stderr is local detail."""
    stderr = f"Traceback\nOSError: {Path.home()}/voice_models/tmp/out.wav not written\n"
    failed = subprocess.CompletedProcess([""], returncode=1, stdout="", stderr=stderr)
    runner = SubprocessScriptRunner(
        Path("/srv/vm"), Path("/srv/vm/.venv/bin/python"), run_process=Mock(return_value=failed)
    )
    with pytest.raises(EngineFailedError) as caught:
        runner.run("tts.py", [], timeout_s=5)
    engine.error = caught.value

    response = client.post("/v1/audio/speech", json={"text": "Hello."})

    assert response.status_code == 502
    assert "/" not in response.json()["error"]["message"].replace("speech.script.failed", "")


def test_engine_failure_is_logged_with_its_code_but_not_the_text(
    client: TestClient, engine: FakeEngine, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine.error = EngineFailedError("broke")

    client.post("/v1/audio/speech", json={"text": SECRET})

    (failed,) = [r for r in speech_logs.records if r.getMessage() == "speech.request.failed"]
    assert failed.__dict__["code"] == "engine_failed"
    assert failed.__dict__["path"] == "/v1/audio/speech"
    assert all(SECRET not in str(r.__dict__) for r in speech_logs.records)


def test_speech_route_emits_a_span(client: TestClient, spans: InMemorySpanExporter) -> None:
    client.post("/v1/audio/speech", json={"text": "Hello."})

    assert "speech.api.SpeechRoutes.speech" in [s.name for s in spans.get_finished_spans()]


def test_transcriptions_route_emits_a_span(client: TestClient, spans: InMemorySpanExporter) -> None:
    _upload(client)

    assert "speech.api.SpeechRoutes.transcriptions" in [s.name for s in spans.get_finished_spans()]


def test_unclassified_speech_error_maps_to_500_not_retryable(
    client: TestClient, engine: FakeEngine
) -> None:
    engine.error = SpeechError("unexpected")

    response = client.post("/v1/audio/speech", json={"text": "Hello."})

    assert response.status_code == 500
    assert response.json()["error"] == {
        "code": "speech_error",
        "message": "unexpected",
        "retryable": False,
    }


def test_speech_cancelled_reports_499_cancelled(engine: FakeEngine, client: TestClient) -> None:
    engine.error = SpeechCancelledError("synthesize was cancelled while running.")

    response = client.post("/v1/audio/speech", json={"text": "Hello."})

    assert response.status_code == 499
    assert response.json()["error"]["code"] == "cancelled"


def test_on_startup_runs_when_the_app_is_served(
    config: SpeechConfig, engine: FakeEngine, ready_path: Path
) -> None:
    started = threading.Event()
    app = create_app(config, engine, ReadinessProbe({}), on_startup=started.set)

    with TestClient(app):
        assert started.wait(5)
