"""Shared fixtures for the speech service tests.

OpenTelemetry's global tracer provider can be installed only once per process,
and `tests/unit/core/conftest.py` may already have installed it. So instead of
reconfiguring, this attaches its own in-memory exporter to whichever SDK
provider is installed. See `docs/tech-debt.md` for the shared-fixture fix.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.core import observability
from onprem_jarvis.speech.api import create_app
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.exceptions import SpeechError
from onprem_jarvis.speech.readiness import ReadinessProbe
from onprem_jarvis.speech.runner import ScriptResult


@pytest.fixture(scope="session")
def _speech_exporter() -> InMemorySpanExporter:
    """Attach one in-memory exporter to the process-wide tracer provider."""
    observability.configure("onprem_jarvis.test", level="DEBUG")
    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider), "observability.configure installs an SDK provider"
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return exporter


@pytest.fixture
def spans(_speech_exporter: InMemorySpanExporter) -> Iterator[InMemorySpanExporter]:
    """Give each test an empty span buffer."""
    _speech_exporter.clear()
    yield _speech_exporter
    _speech_exporter.clear()


@pytest.fixture
def speech_logs(
    caplog: pytest.LogCaptureFixture, _speech_exporter: InMemorySpanExporter
) -> Iterator[pytest.LogCaptureFixture]:
    """Capture `onprem_jarvis.*` records, which do not propagate to the root logger.

    Depends on the session setup so `configure()` has already turned
    propagation off; otherwise each record would be captured twice.
    """
    jarvis_logger = logging.getLogger("onprem_jarvis")
    jarvis_logger.addHandler(caplog.handler)
    caplog.set_level(logging.DEBUG, logger="onprem_jarvis")
    yield caplog
    jarvis_logger.removeHandler(caplog.handler)


@pytest.fixture
def config(tmp_path: Path) -> SpeechConfig:
    """A valid config rooted in a temporary voice-models directory."""
    voice_models = tmp_path / "voice_models"
    work = tmp_path / "work"
    voice_models.mkdir()
    work.mkdir()
    return SpeechConfig.from_env(
        {"SPEECH_VOICE_MODELS_DIR": str(voice_models), "SPEECH_WORK_DIR": str(work)}
    )


@dataclass
class FakeRunner:
    """Stands in for the reference scripts.

    Records each call, snapshots any file passed as an argument while the call
    is live (temp files are gone afterwards), and writes `output_bytes` to the
    `--output` path when one is given.
    """

    result: ScriptResult = field(default_factory=lambda: ScriptResult(stdout="", stderr=""))
    output_bytes: bytes | None = None
    calls: list[tuple[str, list[str], float]] = field(default_factory=list)
    files_seen: dict[str, bytes] = field(default_factory=dict)

    def run(self, script: str, args: Sequence[str], timeout_s: float) -> ScriptResult:
        """Record the call and simulate the script's file output."""
        self.calls.append((script, list(args), timeout_s))
        for arg in args:
            if Path(arg).is_file():
                self.files_seen[arg] = Path(arg).read_bytes()
        if self.output_bytes is not None and "--output" in args:
            Path(args[list(args).index("--output") + 1]).write_bytes(self.output_bytes)
        return self.result


@pytest.fixture
def fake_runner() -> FakeRunner:
    """A runner that succeeds with empty output unless configured otherwise."""
    return FakeRunner()


@pytest.fixture
def work_dir(tmp_path: Path) -> Path:
    """An empty directory for per-request temporary files."""
    path = tmp_path / "work"
    path.mkdir(exist_ok=True)
    return path


OGG = b"OggS-fake-opus"


@dataclass
class FakeEngine:
    """Records calls; raises `error` when set."""

    transcript: str = "hello there"
    error: SpeechError | None = None
    transcribed: list[tuple[bytes, str]] = field(default_factory=list)
    synthesized: list[tuple[str, str]] = field(default_factory=list)
    segments: list[Segment] = field(
        default_factory=lambda: [Segment(b"OggS-one", "One."), Segment(b"OggS-two", "Two.")]
    )
    #: Raised by `synthesize_segments` after it has delivered `segments`.
    segment_error: SpeechError | None = None

    def transcribe(self, audio: bytes, mime: str) -> str:
        if self.error:
            raise self.error
        self.transcribed.append((audio, mime))
        return self.transcript

    def synthesize(
        self, text: str, voice: str, cancel: threading.Event | None = None
    ) -> Iterator[bytes]:
        if self.error:
            raise self.error
        self.synthesized.append((text, voice))
        return iter([OGG[:4], OGG[4:]])

    def synthesize_segments(
        self,
        text: str,
        voice: str,
        on_segment: Callable[[Segment], None],
        cancel: threading.Event | None = None,
    ) -> None:
        if self.error:
            raise self.error
        self.synthesized.append((text, voice))
        for segment in self.segments:
            on_segment(segment)
        if self.segment_error:
            raise self.segment_error


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def ready_path(tmp_path: Path) -> Path:
    path = tmp_path / "asset"
    path.touch()
    return path


@pytest.fixture
def client(config: SpeechConfig, engine: FakeEngine, ready_path: Path) -> TestClient:
    probe = ReadinessProbe({"asset": ready_path})
    return TestClient(create_app(config, engine, probe))
