"""Service logs connect HTTP requests to the lightweight worker's operation IDs."""

from pathlib import Path

import pytest

from onprem_jarvis.core.correlation import correlation_scope

from .fake_worker import FakeModels, Launcher, engine_for


def test_worker_operation_logs_link_http_identity_to_worker_id(
    tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine = engine_for(Launcher(FakeModels()), tmp_path)
    with correlation_scope("a" * 32, "b" * 32):
        engine.transcribe(b"audio", "audio/ogg")
    records = [
        r for r in speech_logs.records if r.getMessage().startswith("speech.worker.request.")
    ]
    assert [r.getMessage() for r in records] == [
        "speech.worker.request.started",
        "speech.worker.request.completed",
    ]
    assert all(r.request_id == "b" * 32 and r.correlation_id == "a" * 32 for r in records)
    assert len({r.worker_request_id for r in records}) == 1
