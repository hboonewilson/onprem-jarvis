"""Correlation context is bounded, task-local and restored after failures."""

import asyncio
import json
import logging

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.core.correlation import (
    CORRELATION_HEADER,
    REQUEST_HEADER,
    correlation_fields,
    correlation_scope,
    incoming_request,
    outgoing_request,
)
from onprem_jarvis.core.observability import JsonFormatter


def test_outgoing_request_injects_trace_and_restores_context(
    spans: InMemorySpanExporter,
) -> None:
    with correlation_scope("a" * 32), outgoing_request("test.request") as headers:
        assert headers[CORRELATION_HEADER] == "a" * 32
        assert len(headers[REQUEST_HEADER]) == 32
        assert headers["traceparent"].split("-")[1] == format(
            trace.get_current_span().get_span_context().trace_id, "032x"
        )
    assert correlation_fields() == {}
    assert spans.get_finished_spans()[-1].name == "test.request"


def test_incoming_request_preserves_remote_parent_and_ids(
    spans: InMemorySpanExporter,
) -> None:
    headers = {
        "traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01",
        CORRELATION_HEADER: "c" * 32,
        REQUEST_HEADER: "d" * 32,
    }
    with incoming_request(headers, "speech.http.request"):
        assert correlation_fields() == {"correlation_id": "c" * 32, "request_id": "d" * 32}
        assert trace.get_current_span().get_span_context().trace_id == int("a" * 32, 16)
    span = spans.get_finished_spans()[-1]
    assert span.parent is not None and span.parent.span_id == int("b" * 16, 16)


@pytest.mark.parametrize("raw", [None, "", "secret@example.com", "x" * 4096, "0" * 32])
def test_incoming_request_replaces_invalid_ids_without_logging_them(
    raw: str | None, spans: InMemorySpanExporter
) -> None:
    headers = {} if raw is None else {CORRELATION_HEADER: raw, REQUEST_HEADER: raw}
    with incoming_request(headers, "speech.http.request"):
        fields = correlation_fields()
        assert len(fields["request_id"]) == len(fields["correlation_id"]) == 32
        assert fields["request_id"] != raw
        record = logging.LogRecord("onprem_jarvis.test", logging.INFO, "", 0, "test", (), None)
        payload = json.loads(JsonFormatter().format(record))
        assert payload["correlation_id"] == fields["correlation_id"]
    assert correlation_fields() == {}


def test_concurrent_request_contexts_stay_separate_after_cancellation(
    spans: InMemorySpanExporter,
) -> None:
    async def run() -> None:
        entered = asyncio.Event()
        release = asyncio.Event()

        async def cancelled() -> None:
            with correlation_scope("a" * 32):
                entered.set()
                await release.wait()

        task = asyncio.create_task(cancelled())
        await entered.wait()
        with correlation_scope("b" * 32):
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert correlation_fields()["correlation_id"] == "b" * 32
        assert correlation_fields() == {}

    asyncio.run(run())


def test_malformed_trace_context_starts_a_fresh_recording_span(
    spans: InMemorySpanExporter,
) -> None:
    with incoming_request({"traceparent": "secret-not-a-trace"}, "speech.http.request"):
        assert trace.get_current_span().is_recording()
    [span] = spans.get_finished_spans()
    assert span.parent is None
