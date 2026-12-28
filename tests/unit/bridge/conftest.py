"""Shared fixtures for bridge tests.

OpenTelemetry's global tracer provider can be installed only once per process.
If another package already installed it, this attaches an in-memory exporter to
it. If this package has to install it — bridge tests are collected before core —
it puts the globals back afterwards, because `tests/unit/core/conftest.py` must
install its own provider to see spans. The `onprem_jarvis` logger does not propagate to
the root logger, so `logs` attaches pytest's capture handler to it directly.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import opentelemetry.metrics._internal as metrics_internal
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.util._once import Once

from onprem_jarvis.core import observability

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="package")
def _bridge_exporter() -> Iterator[InMemorySpanExporter]:
    """Attach one in-memory exporter to the live SDK tracer provider."""
    installed_here = not isinstance(trace.get_tracer_provider(), TracerProvider)
    if installed_here:
        observability.configure("onprem_jarvis.test", level="DEBUG")
    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    yield exporter
    if installed_here:
        _reset_otel_globals()


def _reset_otel_globals() -> None:
    """Undo this package's global install, as OTel's own test utilities do.

    Private OTel attributes, used only here; the real fix is one shared
    observability fixture in `tests/conftest.py` (see docs/tech-debt.md).
    """
    trace._TRACER_PROVIDER_SET_ONCE = Once()
    trace._TRACER_PROVIDER = None
    metrics_internal._METER_PROVIDER_SET_ONCE = Once()
    metrics_internal._METER_PROVIDER = None
    observability.reset_for_tests()


@pytest.fixture
def spans(_bridge_exporter: InMemorySpanExporter) -> Iterator[InMemorySpanExporter]:
    """Give each test an empty span buffer."""
    _bridge_exporter.clear()
    yield _bridge_exporter
    _bridge_exporter.clear()


@pytest.fixture
def logs(
    caplog: pytest.LogCaptureFixture, _bridge_exporter: InMemorySpanExporter
) -> Iterator[pytest.LogCaptureFixture]:
    """Capture records from the non-propagating `onprem_jarvis` logger tree."""
    jarvis_logger = logging.getLogger("onprem_jarvis")
    jarvis_logger.addHandler(caplog.handler)
    caplog.set_level(logging.DEBUG, logger="onprem_jarvis")
    yield caplog
    jarvis_logger.removeHandler(caplog.handler)


@pytest.fixture(scope="session")
def reply_ogg() -> bytes:
    """A small, real mono 48 kHz Ogg/Opus file, standing in for TTS output."""
    return (FIXTURES / "reply.ogg").read_bytes()
