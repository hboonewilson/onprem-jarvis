"""The worker's request loop, driven with fake models: no torch, no GPU."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from onprem_jarvis.speech_worker.protocol import (
    Reply,
    Request,
    decode_reply,
    encode_request,
    segment_path,
)
from onprem_jarvis.speech_worker.serve import Cancelled, SegmentSink, is_fatal, serve


class FakeModels:
    def __init__(self) -> None:
        self.unit_started = threading.Event()
        self.release = threading.Event()
        self.synthesized: list[str] = []
        self.fail_with: Exception | None = None
        self.pause_after_first = False

    def transcribe(self, audio_path: Path, language: str) -> tuple[str, dict[str, float]]:
        if self.fail_with is not None:
            raise self.fail_with
        return f"heard {audio_path.name} in {language}", {"transcription_seconds": 0.3}

    def synthesize(
        self,
        text: str,
        output_path: Path,
        speaker: str,
        instruct: str,
        cancelled: Callable[[], bool],
        on_segment: SegmentSink | None = None,
    ) -> dict[str, float]:
        for unit in range(3):
            self.unit_started.set()
            deadline = time.monotonic() + 5
            while not (self.release.is_set() or cancelled()) and time.monotonic() < deadline:
                time.sleep(0.01)
            if cancelled():
                raise Cancelled
            if on_segment is not None:
                segment_path(output_path, unit).write_bytes(b"OggS")
                on_segment(unit, f"Unit {unit}.", {"render_seconds": 0.5})
                if unit == 0 and self.pause_after_first:
                    self.release.clear()  # hold until the test cancels
        if on_segment is not None:
            self.synthesized.append(text)
            return {"units": 3.0}
        output_path.write_bytes(b"OggS")
        self.synthesized.append(text)
        return {"units": 3.0}

    def diagnostics(self) -> dict[str, float]:
        return {"vram_mib": 6360.0}


class Pipe:
    """Feeds `serve` its stdin lines from the test, and collects its replies."""

    def __init__(self, models: FakeModels) -> None:
        self._lines: queue.Queue[str | None] = queue.Queue()
        self.replies: queue.Queue[Reply] = queue.Queue()
        self.exit_code: int | None = None
        self._thread = threading.Thread(target=self._run, args=(models,), daemon=True)
        self._thread.start()

    def _run(self, models: FakeModels) -> None:
        self.exit_code = serve(models, self._iterate(), lambda line: self._reply(line))

    def _iterate(self) -> Iterator[str]:
        while (line := self._lines.get()) is not None:
            yield line

    def _reply(self, line: str) -> None:
        assert line.endswith("\n")
        self.replies.put(decode_reply(line))

    def send(self, request: Request) -> None:
        self._lines.put(encode_request(request) + "\n")

    def raw(self, line: str) -> None:
        self._lines.put(line)

    def reply(self) -> Reply:
        return self.replies.get(timeout=5)

    def close(self) -> int | None:
        self._lines.put(None)
        self._thread.join(timeout=5)
        return self.exit_code


@pytest.fixture
def models() -> FakeModels:
    return FakeModels()


def test_ping_answers_with_diagnostics(models: FakeModels) -> None:
    pipe = Pipe(models)

    pipe.send(Request(1, "ping"))

    assert pipe.reply() == Reply(1, ok=True, diagnostics={"vram_mib": 6360.0})
    assert pipe.close() == 0


def test_transcribe_returns_the_text(models: FakeModels) -> None:
    pipe = Pipe(models)

    pipe.send(Request(2, "transcribe", {"audio_path": "/w/input.mp4", "language": "en"}))

    reply = pipe.reply()
    assert reply.ok and reply.text == "heard input.mp4 in en"
    assert reply.diagnostics == {"transcription_seconds": 0.3}
    pipe.close()


def test_synthesize_reads_text_from_its_file(models: FakeModels, tmp_path: Path) -> None:
    models.release.set()
    (tmp_path / "t.txt").write_text("Hello there.", encoding="utf-8")
    pipe = Pipe(models)

    pipe.send(Request(3, "synthesize", _synth_params(tmp_path)))

    assert pipe.reply().ok
    assert models.synthesized == ["Hello there."]
    assert (tmp_path / "o.ogg").read_bytes() == b"OggS"
    pipe.close()


def test_synthesize_in_segments_announces_each_before_the_final_reply(
    models: FakeModels, tmp_path: Path
) -> None:
    models.release.set()
    (tmp_path / "t.txt").write_text("One. Two. Three.", encoding="utf-8")
    pipe = Pipe(models)

    pipe.send(Request(3, "synthesize", {**_synth_params(tmp_path), "segments": "1"}))

    events = [pipe.reply() for _ in range(4)]
    assert events[:3] == [
        Reply(
            3,
            ok=True,
            event="segment",
            segment=i,
            text=f"Unit {i}.",
            diagnostics={"render_seconds": 0.5},
        )
        for i in range(3)
    ]
    assert events[3] == Reply(3, ok=True, diagnostics={"units": 3.0})
    assert segment_path(tmp_path / "o.ogg", 2).read_bytes() == b"OggS"
    assert not (tmp_path / "o.ogg").exists()
    pipe.close()


def test_cancel_after_a_segment_ends_with_cancelled(models: FakeModels, tmp_path: Path) -> None:
    models.release.set()
    models.pause_after_first = True
    (tmp_path / "t.txt").write_text("One. Two. Three.", encoding="utf-8")
    pipe = Pipe(models)
    pipe.send(Request(4, "synthesize", {**_synth_params(tmp_path), "segments": "1"}))
    assert pipe.reply().event == "segment"

    pipe.send(Request(4, "cancel"))

    assert pipe.reply() == Reply(4, ok=False, error="cancelled")
    pipe.close()


def test_cancel_while_synthesizing_stops_it_and_keeps_serving(
    models: FakeModels, tmp_path: Path
) -> None:
    (tmp_path / "t.txt").write_text("Long reply.", encoding="utf-8")
    pipe = Pipe(models)
    pipe.send(Request(4, "synthesize", _synth_params(tmp_path)))
    assert models.unit_started.wait(timeout=5)

    pipe.send(Request(4, "cancel"))

    assert pipe.reply() == Reply(4, ok=False, error="cancelled")
    assert models.synthesized == []
    pipe.send(Request(5, "ping"))
    assert pipe.reply().ok
    pipe.close()


def test_cancel_before_a_request_is_read_skips_it(models: FakeModels, tmp_path: Path) -> None:
    pipe = Pipe(models)

    pipe.send(Request(6, "cancel"))
    pipe.send(Request(6, "synthesize", _synth_params(tmp_path)))

    assert pipe.reply() == Reply(6, ok=False, error="cancelled")
    assert not models.unit_started.is_set()
    pipe.close()


def test_a_failure_is_reported_by_type_name_only(models: FakeModels) -> None:
    models.fail_with = ValueError("No audio decoded from /w/secret-name.mp4")
    pipe = Pipe(models)

    pipe.send(Request(7, "transcribe", {"audio_path": "/w/x.mp4"}))

    assert pipe.reply() == Reply(7, ok=False, error="failed", detail="ValueError", fatal=False)
    assert pipe.close() == 0


def test_a_cuda_failure_is_fatal_and_ends_the_worker(models: FakeModels) -> None:
    models.fail_with = RuntimeError("CUDA error: an illegal memory access was encountered")
    pipe = Pipe(models)

    pipe.send(Request(8, "transcribe", {"audio_path": "/w/x.mp4"}))

    assert pipe.reply().fatal is True
    pipe._thread.join(timeout=5)
    assert pipe.exit_code == 3


def test_a_malformed_line_is_skipped(models: FakeModels) -> None:
    pipe = Pipe(models)

    pipe.raw("garbage\n")
    pipe.send(Request(9, "ping"))

    assert pipe.reply().id == 9
    pipe.close()


@pytest.mark.parametrize(
    ("error", "fatal"),
    [
        (RuntimeError("CUDA error: device-side assert triggered"), True),
        (type("OutOfMemoryError", (RuntimeError,), {})("Tried to allocate"), True),
        (ValueError("No audio decoded"), False),
    ],
)
def test_is_fatal(error: Exception, fatal: bool) -> None:
    assert is_fatal(error) is fatal


def _synth_params(tmp_path: Path) -> dict[str, str]:
    return {
        "text_path": str(tmp_path / "t.txt"),
        "output_path": str(tmp_path / "o.ogg"),
        "speaker": "Aiden",
        "instruct": "Speak clearly.",
    }
