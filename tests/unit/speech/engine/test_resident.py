"""ResidentEngine: one warm worker, supervised. Driven with an in-thread worker."""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from onprem_jarvis.speech.engine.worker_process import SOURCE_DIR, subprocess_launcher
from onprem_jarvis.speech.exceptions import (
    EngineFailedError,
    EngineTimeoutError,
    GpuBusyError,
    InvalidSpeechInputError,
    SpeechCancelledError,
)

from .fake_worker import FakeModels, Launcher, engine_for


@pytest.fixture
def models() -> FakeModels:
    return FakeModels()


def test_transcribe_returns_the_stripped_text(models: FakeModels, tmp_path: Path) -> None:
    engine = engine_for(Launcher(models), tmp_path)

    assert engine.transcribe(b"audio", "audio/mp4; codecs=mp4a.40.2") == "heard .mp4"


def test_synthesize_returns_the_rendered_file(models: FakeModels, tmp_path: Path) -> None:
    engine = engine_for(Launcher(models), tmp_path)

    audio = b"".join(engine.synthesize("Hello there.", "Aiden"))

    assert audio == b"OggS:Aiden"
    assert models.texts == ["Hello there."]


def test_temp_files_are_removed(models: FakeModels, tmp_path: Path) -> None:
    engine = engine_for(Launcher(models), tmp_path)

    engine.transcribe(b"audio", "audio/ogg")
    b"".join(engine.synthesize("Hi.", "Aiden"))

    assert list(tmp_path.iterdir()) == []


def test_user_text_never_travels_in_the_request_line(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)

    b"".join(engine.synthesize("my secret plans", "Aiden"))

    assert not any("secret" in line for line in launcher.workers[0].sent)


def test_the_worker_is_started_once_and_reused(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)

    engine.start()
    engine.transcribe(b"a", "audio/ogg")
    engine.transcribe(b"b", "audio/ogg")

    assert len(launcher.workers) == 1
    assert engine.ready()


def test_not_ready_before_start(models: FakeModels, tmp_path: Path) -> None:
    assert not engine_for(Launcher(models), tmp_path).ready()


def test_not_ready_while_the_worker_is_still_loading(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models, announce=False)
    engine = engine_for(launcher, tmp_path, start_timeout_s=1.0)
    starting = threading.Thread(target=lambda: _swallow(engine.start))
    starting.start()
    _wait_for(lambda: len(launcher.workers) == 1)

    assert not engine.ready()
    starting.join(5)


def test_a_worker_that_never_announces_ready_is_killed(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models, announce=False)
    engine = engine_for(launcher, tmp_path, start_timeout_s=0.2)

    with pytest.raises(EngineFailedError, match="ready"):
        engine.start()

    assert launcher.workers[0].killed
    assert not engine.ready()


def test_a_hung_request_times_out_and_the_next_one_restarts(
    models: FakeModels, tmp_path: Path
) -> None:
    launcher = Launcher(models, mute=True)
    engine = engine_for(launcher, tmp_path, timeout_s=0.2)

    with pytest.raises(EngineTimeoutError):
        engine.transcribe(b"a", "audio/ogg")
    launcher.options["mute"] = False

    assert engine.transcribe(b"a", "audio/ogg") == "heard .ogg"
    assert launcher.workers[0].killed
    assert len(launcher.workers) == 2


def test_a_worker_that_died_while_idle_is_replaced_without_failing_a_request(
    models: FakeModels, tmp_path: Path
) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    engine.start()

    launcher.workers[0].die()
    _wait_for(lambda: not engine.ready())

    assert engine.transcribe(b"a", "audio/ogg") == "heard .ogg"
    assert len(launcher.workers) == 2


def test_a_worker_that_dies_mid_request_fails_it_and_is_replaced(
    models: FakeModels, tmp_path: Path
) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    models.hold.set()
    threading.Thread(
        target=lambda: (models.unit_started.wait(5), launcher.workers[0].die())
    ).start()

    with pytest.raises(EngineFailedError, match="exited"):
        b"".join(engine.synthesize("Hi.", "Aiden"))

    models.hold.clear()
    assert engine.transcribe(b"a", "audio/ogg") == "heard .ogg"
    assert len(launcher.workers) == 2


def test_a_failure_names_the_exception_type_and_keeps_the_worker(
    models: FakeModels, tmp_path: Path
) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    models.fail_with = ValueError("No audio decoded")

    with pytest.raises(EngineFailedError, match="ValueError"):
        engine.transcribe(b"a", "audio/ogg")

    models.fail_with = None
    assert engine.transcribe(b"a", "audio/ogg") == "heard .ogg"
    assert len(launcher.workers) == 1


def test_a_fatal_failure_replaces_the_worker(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    models.fail_with = RuntimeError("CUDA error: illegal memory access")

    with pytest.raises(EngineFailedError):
        engine.transcribe(b"a", "audio/ogg")

    models.fail_with = None
    engine.transcribe(b"a", "audio/ogg")
    assert len(launcher.workers) == 2


def test_cancel_while_running_stops_the_synthesis_and_keeps_the_worker(
    models: FakeModels, tmp_path: Path
) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    models.hold.set()
    cancel = threading.Event()
    threading.Thread(target=lambda: (models.unit_started.wait(5), cancel.set())).start()

    with pytest.raises(SpeechCancelledError):
        b"".join(engine.synthesize("Long reply.", "Aiden", cancel))

    assert models.texts == []
    models.hold.clear()
    assert b"".join(engine.synthesize("Next.", "Aiden")) == b"OggS:Aiden"
    assert len(launcher.workers) == 1


def test_cancel_while_queued_never_reaches_the_worker(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    engine.start()
    models.hold.set()
    first = threading.Thread(target=lambda: b"".join(engine.synthesize("First.", "Aiden")))
    first.start()
    assert models.unit_started.wait(5)
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(SpeechCancelledError):
        b"".join(engine.synthesize("Second.", "Aiden", cancel))

    models.hold.clear()
    first.join(5)
    assert models.texts == ["First."]
    assert sum('"synthesize"' in line for line in launcher.workers[0].sent) == 1


@pytest.mark.parametrize("call", ["transcribe", "synthesize"])
def test_empty_input_is_refused_before_the_worker(
    models: FakeModels, tmp_path: Path, call: str
) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)

    with pytest.raises(InvalidSpeechInputError):
        if call == "transcribe":
            engine.transcribe(b"", "audio/ogg")
        else:
            b"".join(engine.synthesize("   ", "Aiden"))

    assert launcher.workers == []


def test_completion_logs_sizes_and_timings_but_no_text(
    models: FakeModels, tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine = engine_for(Launcher(models), tmp_path)

    engine.transcribe(b"audio", "audio/ogg")
    b"".join(engine.synthesize("my secret plans", "Aiden"))

    [stt] = [r for r in speech_logs.records if r.getMessage() == "speech.transcription.completed"]
    assert stt.__dict__["transcription_seconds"] == 0.25
    assert "heard" not in str(stt.__dict__)
    assert "secret" not in speech_logs.text


def completed(logs: pytest.LogCaptureFixture, op: str) -> list[dict[str, object]]:
    return [r.__dict__ for r in logs.records if r.getMessage() == f"speech.{op}.completed"]


def test_completion_logs_how_long_the_request_queued(
    models: FakeModels, tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine = engine_for(Launcher(models), tmp_path)
    engine.start()
    models.hold.set()
    first = threading.Thread(target=lambda: b"".join(engine.synthesize("First.", "Aiden")))
    first.start()
    assert models.unit_started.wait(5)
    second = threading.Thread(target=lambda: engine.transcribe(b"a", "audio/ogg"))
    second.start()

    time.sleep(0.3)
    models.hold.clear()
    first.join(5)
    second.join(5)

    [tts] = completed(speech_logs, "synthesis")
    [stt] = completed(speech_logs, "transcription")
    assert isinstance(tts["queue_seconds"], float)
    assert tts["queue_seconds"] < 0.2
    assert isinstance(stt["queue_seconds"], float)
    assert stt["queue_seconds"] >= 0.25


def test_a_request_queued_past_the_wait_budget_is_refused_as_busy(
    models: FakeModels, tmp_path: Path
) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path, queue_wait_s=0.2)
    engine.start()
    models.hold.set()
    first = threading.Thread(target=lambda: b"".join(engine.synthesize("First.", "Aiden")))
    first.start()
    assert models.unit_started.wait(5)

    with pytest.raises(GpuBusyError):
        engine.transcribe(b"a", "audio/ogg")

    models.hold.clear()
    first.join(5)
    assert not any('"transcribe"' in line for line in launcher.workers[0].sent)


def test_concurrent_requests_take_turns(models: FakeModels, tmp_path: Path) -> None:
    engine = engine_for(Launcher(models), tmp_path)
    results: list[str] = []
    threads = [
        threading.Thread(target=lambda: results.append(engine.transcribe(b"a", "audio/ogg")))
        for _ in range(4)
    ]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)

    assert results == ["heard .ogg"] * 4


def test_malformed_and_stale_replies_are_skipped(
    models: FakeModels, tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine = engine_for(Launcher(models, noise=True), tmp_path)

    assert engine.transcribe(b"a", "audio/ogg") == "heard .ogg"
    assert "speech.worker.reply.rejected" in [r.getMessage() for r in speech_logs.records]


def test_a_worker_gone_without_eof_fails_the_send_and_is_replaced(
    models: FakeModels, tmp_path: Path
) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    engine.start()
    launcher.workers[0].break_pipe()

    with pytest.raises(EngineFailedError, match="had exited"):
        engine.transcribe(b"a", "audio/ogg")

    assert engine.transcribe(b"a", "audio/ogg") == "heard .ogg"


def test_success_without_an_audio_file_is_a_failure(models: FakeModels, tmp_path: Path) -> None:
    models.write_output = False
    engine = engine_for(Launcher(models), tmp_path)

    with pytest.raises(EngineFailedError, match="no audio"):
        b"".join(engine.synthesize("Hi.", "Aiden"))


def test_source_dir_is_the_directory_holding_the_onprem_jarvis_package() -> None:
    assert (SOURCE_DIR / "onprem_jarvis" / "speech_worker" / "__main__.py").is_file()


def test_subprocess_launcher_talks_to_a_real_process(tmp_path: Path) -> None:
    (tmp_path / "echo_worker.py").write_text(
        "import sys\n"
        'print(\'{"id": null, "ok": true, "event": "ready"}\', flush=True)\n'
        "for line in sys.stdin:\n"
        '    print(line.strip().replace(\'"op": "ping"\', \'"ok": true\'), flush=True)\n'
    )
    launch = subprocess_launcher(Path(sys.executable), tmp_path, module="echo_worker")
    engine = engine_for(launch, tmp_path, timeout_s=10, start_timeout_s=10, queue_wait_s=10)

    engine.start()

    assert engine.ready()
    worker = launch()
    assert '"ready"' in worker.readline()
    worker.kill()
    assert worker.readline() == ""


def _wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "condition never became true"
        time.sleep(0.005)


def _swallow(call: Callable[[], None]) -> None:
    with contextlib.suppress(EngineFailedError):
        call()
