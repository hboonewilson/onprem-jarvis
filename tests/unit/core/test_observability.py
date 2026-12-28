"""Behavior of logging, tracing and the @traced decorator."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import cast

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.core.log_sink import LogFileSettings
from onprem_jarvis.core.observability import (
    JsonFormatter,
    configure,
    get_logger,
    log_fields,
    redact,
    reset_for_tests,
    traced,
)


class _Worker:
    """Collaborator used to assert on span naming for methods."""

    @traced
    def do_work(self, n: int) -> int:
        return n * 2

    @traced
    def explode(self) -> None:
        raise ValueError("bad input")

    @traced
    async def do_work_async(self, n: int) -> int:
        return n + 1


def test_traced_sync_method_emits_span_named_module_class_method(
    spans: InMemorySpanExporter,
) -> None:
    """Span names must be <module>.<Class>.<method> so traces are navigable."""
    assert _Worker().do_work(21) == 42
    (span,) = spans.get_finished_spans()
    assert span.name.endswith("_Worker.do_work")
    assert span.attributes is not None
    assert float(cast(float, span.attributes["duration_ms"])) >= 0


def test_traced_free_function_omits_class_segment(spans: InMemorySpanExporter) -> None:
    """A module-level function has no class, so the name must not invent one."""

    @traced
    def compute() -> str:
        return "ok"

    assert compute() == "ok"
    (span,) = spans.get_finished_spans()
    assert span.name.endswith(".compute")


def test_traced_records_exception_type_and_reraises(spans: InMemorySpanExporter) -> None:
    """Failures must stay visible: the span records them and the error propagates."""
    with pytest.raises(ValueError):
        _Worker().explode()
    (span,) = spans.get_finished_spans()
    assert span.attributes is not None
    assert span.attributes["exception.type"] == "ValueError"
    assert span.status.is_ok is False


def test_traced_supports_coroutines(spans: InMemorySpanExporter) -> None:
    """The bridge is async, so @traced must wrap coroutines too."""
    import asyncio

    assert asyncio.run(_Worker().do_work_async(1)) == 2
    (span,) = spans.get_finished_spans()
    assert span.name.endswith("_Worker.do_work_async")


def test_traced_async_generator_span_covers_iteration_and_cancellation(
    spans: InMemorySpanExporter,
) -> None:
    import asyncio
    from collections.abc import AsyncIterator

    from opentelemetry import trace

    observed: list[bool] = []

    @traced
    async def generate() -> AsyncIterator[int]:
        observed.append(trace.get_current_span().is_recording())
        yield 1
        raise asyncio.CancelledError

    async def run() -> None:
        with pytest.raises(asyncio.CancelledError):
            async for _ in generate():
                assert spans.get_finished_spans() == ()

    asyncio.run(run())
    assert observed == [True]
    [span] = spans.get_finished_spans()
    assert span.status.is_ok is False


def test_traced_stream_early_close_finishes_inner_cleanup_before_return(
    spans: InMemorySpanExporter,
) -> None:
    import asyncio
    from collections.abc import AsyncIterator

    from onprem_jarvis.core.correlation import correlation_fields, correlation_scope

    closed: list[bool] = []

    @traced
    async def generate() -> AsyncIterator[int]:
        with correlation_scope("a" * 32):
            try:
                yield 1
                yield 2
            finally:
                closed.append(True)

    async def run() -> None:
        stream = generate()
        assert await anext(stream) == 1
        await stream.aclose()
        assert closed == [True]
        assert correlation_fields() == {}

    asyncio.run(run())


def test_configure_is_idempotent(spans: InMemorySpanExporter) -> None:
    """Importing a module must not be able to reconfigure a running service."""
    before = len(logging.getLogger("onprem_jarvis").handlers)
    configure("onprem_jarvis.other")
    assert len(logging.getLogger("onprem_jarvis").handlers) == before


def test_json_formatter_emits_event_level_and_caller_fields() -> None:
    """Logs are events with fields, not prose."""
    record = logging.LogRecord(
        name="onprem_jarvis.bridge.turn",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="turn.started",
        args=None,
        exc_info=None,
    )
    record.turn_id = "t-1"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["event"] == "turn.started"
    assert payload["level"] == "INFO"
    assert payload["turn_id"] == "t-1"
    assert "trace_id" not in payload


def test_json_formatter_adds_trace_correlation_inside_a_span(
    spans: InMemorySpanExporter,
) -> None:
    """Every line inside a span must carry trace_id so logs join to traces."""
    captured: list[str] = []

    @traced
    def emit() -> None:
        record = logging.LogRecord(
            name="onprem_jarvis.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="work.done",
            args=None,
            exc_info=None,
        )
        captured.append(JsonFormatter().format(record))

    emit()
    payload = json.loads(captured[0])
    assert len(payload["trace_id"]) == 32
    assert len(payload["span_id"]) == 16


def test_get_logger_stays_under_the_onprem_jarvis_tree() -> None:
    """Loggers must inherit the JSON handler rather than bypass it."""
    assert get_logger("onprem_jarvis.speech.api").name == "onprem_jarvis.speech.api"
    assert get_logger("thirdparty.thing").name == "onprem_jarvis.thirdparty.thing"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("abcdefgh", "***efgh"), ("abc", "***"), ("", "***")],
)
def test_redact_keeps_only_a_tail(value: str, expected: str) -> None:
    """Secrets are logged as identifiers, never in full."""
    assert redact(value) == expected


def test_log_fields_returns_its_keywords() -> None:
    """log_fields exists to make `extra=` a type-checked call."""
    assert log_fields(turn="t-1", chars=12) == {"turn": "t-1", "chars": 12}


def test_configure_without_a_log_file_installs_only_the_stream_handler() -> None:
    """The file sink is opt-in: an unconfigured service logs exactly as before."""
    reset_for_tests()
    try:
        configure("onprem_jarvis.nofile")
        (handler,) = logging.getLogger("onprem_jarvis").handlers
        assert isinstance(handler, logging.StreamHandler)
    finally:
        reset_for_tests()


def test_configure_with_a_log_file_keeps_the_stream_handler_and_adds_the_file(
    tmp_path: Path,
) -> None:
    """The file is additional. `docker logs` must keep working unchanged."""
    reset_for_tests()
    try:
        configure("onprem_jarvis.withfile", log_file=LogFileSettings(tmp_path / "bridge.log"))
        handlers = logging.getLogger("onprem_jarvis").handlers
        assert [type(handler).__name__ for handler in handlers] == [
            "StreamHandler",
            "WatchedFileHandler",
        ]
    finally:
        for handler in logging.getLogger("onprem_jarvis").handlers:
            handler.close()
        reset_for_tests()


def test_configure_with_a_log_file_writes_json_lines_to_it(tmp_path: Path) -> None:
    """The durable record must be the same structured JSON as the stream."""
    target = tmp_path / "bridge.log"
    reset_for_tests()
    try:
        configure("onprem_jarvis.tofile", log_file=LogFileSettings(target))
        get_logger("onprem_jarvis.bridge.turn").info("turn.started", extra={"chars": 12})
    finally:
        for handler in logging.getLogger("onprem_jarvis").handlers:
            handler.close()
        reset_for_tests()

    (line,) = target.read_text(encoding="utf-8").splitlines()
    assert json.loads(line)["event"] == "turn.started"
    assert json.loads(line)["chars"] == 12


def test_reset_for_tests_allows_reconfiguration() -> None:
    """Fixtures depend on this to re-install the log handler between tests."""
    reset_for_tests()
    configure("onprem_jarvis.reconfigured", level="DEBUG")
    assert logging.getLogger("onprem_jarvis").level == logging.DEBUG
    assert len(logging.getLogger("onprem_jarvis").handlers) == 1
