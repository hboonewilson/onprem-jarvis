"""Shared observability fixtures.

Tests run with in-memory exporters so spans and metrics can be asserted, never
with a real collector.

OpenTelemetry's global tracer provider can only be installed once per process:
a second `set_tracer_provider` is ignored with a warning. So configuration is
session-scoped and the exporter is cleared per test, rather than reconfiguring
and silently keeping the first provider.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.core import observability


@pytest.fixture(scope="session")
def session_exporter() -> InMemorySpanExporter:
    """Install observability once for the whole session."""
    exporter = InMemorySpanExporter()
    observability.reset_for_tests()
    observability.configure("onprem_jarvis.test", level="DEBUG", span_exporter=exporter)
    return exporter


@pytest.fixture
def spans(session_exporter: InMemorySpanExporter) -> Iterator[InMemorySpanExporter]:
    """Give each test an empty span buffer."""
    session_exporter.clear()
    # A prior test may have cleared the configured flag; this is a no-op otherwise.
    observability.configure("onprem_jarvis.test", level="DEBUG", span_exporter=session_exporter)
    yield session_exporter
    session_exporter.clear()
