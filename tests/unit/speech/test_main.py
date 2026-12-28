"""Tests for `onprem_jarvis.speech.__main__`."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from onprem_jarvis.core.exceptions import ConfigError
from onprem_jarvis.speech.__main__ import build_app, main, start_worker
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.exceptions import EngineFailedError


def test_build_app_serves_every_spec_route(config: SpeechConfig) -> None:
    app = build_app(config)

    paths = {getattr(route, "path", None) for route in app.routes}
    assert {"/health", "/ready", "/v1/audio/transcriptions", "/v1/audio/speech"} <= paths


def test_build_app_reports_not_ready_without_the_voice_models_install(
    config: SpeechConfig,
) -> None:
    response = TestClient(build_app(config)).get("/ready")

    assert response.status_code == 503
    assert response.json()["checks"]["whisper_model"] is False


def test_main_serves_the_app_on_the_configured_host_and_port(tmp_path: Path) -> None:
    serve = Mock()

    main({"SPEECH_VOICE_MODELS_DIR": str(tmp_path), "SPEECH_PORT": "9123"}, serve=serve)

    ((app,), kwargs) = serve.call_args
    assert isinstance(app, FastAPI)
    assert (kwargs["host"], kwargs["port"]) == ("127.0.0.1", 9123)


def test_main_logs_startup_with_the_gpu_lock_path(
    tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    main({"SPEECH_VOICE_MODELS_DIR": str(tmp_path)}, serve=Mock())

    (started,) = [r for r in speech_logs.records if r.getMessage() == "speech.service.starting"]
    assert started.__dict__["gpu_lock_path"] == str(tmp_path / ".gpu.lock")


def test_main_with_bad_config_logs_and_raises_config_error(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    serve = Mock()

    with pytest.raises(ConfigError):
        main({"SPEECH_PORT": "nope"}, serve=serve)

    assert "speech.config.invalid" in [r.getMessage() for r in speech_logs.records]
    serve.assert_not_called()


def test_build_app_resident_reports_the_worker_in_ready(config: SpeechConfig) -> None:
    response = TestClient(build_app(config)).get("/ready")

    assert response.json()["checks"]["worker"] is False


def test_build_app_cold_has_no_worker_check(tmp_path: Path) -> None:
    config = SpeechConfig.from_env(
        {"SPEECH_VOICE_MODELS_DIR": str(tmp_path), "SPEECH_ENGINE": "cold"}
    )

    response = TestClient(build_app(config)).get("/ready")

    assert "worker" not in response.json()["checks"]


def test_start_worker_logs_a_failure_instead_of_raising(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    engine = Mock(**{"start.side_effect": EngineFailedError("no ready")})

    start_worker(engine)

    assert "speech.worker.start_failed" in [r.getMessage() for r in speech_logs.records]


def test_main_without_a_token_warns_that_every_route_is_open(
    tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    main({"SPEECH_VOICE_MODELS_DIR": str(tmp_path)}, serve=Mock())

    (started,) = [r for r in speech_logs.records if r.getMessage() == "speech.service.starting"]
    assert started.__dict__["authenticated"] is False
    assert "speech.auth.disabled" in speech_logs.messages


def test_main_on_a_non_loopback_host_without_a_token_refuses_to_serve(
    tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    """Binding the network open was a warning; it must now stop the service."""
    serve = Mock()
    env = {"SPEECH_VOICE_MODELS_DIR": str(tmp_path), "SPEECH_HOST": "0.0.0.0"}

    with pytest.raises(ConfigError, match="SPEECH_API_TOKEN"):
        main(env, serve=serve)

    serve.assert_not_called()
    assert "speech.config.invalid" in [r.getMessage() for r in speech_logs.records]


def test_main_with_a_token_does_not_warn(
    tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    env = {"SPEECH_VOICE_MODELS_DIR": str(tmp_path), "SPEECH_API_TOKEN": "a" * 24}

    main(env, serve=Mock())

    (started,) = [r for r in speech_logs.records if r.getMessage() == "speech.service.starting"]
    assert started.__dict__["authenticated"] is True
    assert "speech.auth.disabled" not in speech_logs.messages
    assert "aaaa" not in speech_logs.text
