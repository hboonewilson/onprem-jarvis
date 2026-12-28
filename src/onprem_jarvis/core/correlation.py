"""Task-local correlation and W3C trace context, shared across HTTP boundaries."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

CORRELATION_HEADER = "x-jarvis-correlation-id"
REQUEST_HEADER = "x-jarvis-request-id"
_ID = re.compile(r"\A[0-9a-f]{32}\Z")
_FIELDS: ContextVar[dict[str, str] | None] = ContextVar("correlation", default=None)
_PROPAGATOR = TraceContextTextMapPropagator()


def new_id() -> str:
    """Generate an opaque identifier containing no caller text."""
    return uuid4().hex


def _validated(raw: str | None) -> str:
    return raw if raw and _ID.fullmatch(raw) and raw != "0" * 32 else new_id()


def correlation_fields() -> dict[str, str]:
    """Return a copy of this task's safe correlation fields."""
    return dict(_FIELDS.get() or {})


@contextmanager
def correlation_scope(correlation_id: str | None, request_id: str = "") -> Iterator[None]:
    """Bind bounded opaque IDs and restore the previous context on every exit."""
    fields = {"correlation_id": _validated(correlation_id)}
    if request_id:
        fields["request_id"] = _validated(request_id)
    token = _FIELDS.set(fields)
    try:
        yield
    finally:
        _FIELDS.reset(token)


def _attributes(span: trace.Span) -> None:
    for key, value in correlation_fields().items():
        span.set_attribute(key, value)


@contextmanager
def outgoing_request(operation: str) -> Iterator[dict[str, str]]:
    """Give one HTTP operation a unique request ID, child span and safe headers."""
    correlation_id = correlation_fields().get("correlation_id")
    with (
        correlation_scope(correlation_id, new_id()),
        trace.get_tracer(__name__).start_as_current_span(
            operation, kind=trace.SpanKind.CLIENT
        ) as span,
    ):
        _attributes(span)
        fields = correlation_fields()
        headers = {
            CORRELATION_HEADER: fields["correlation_id"],
            REQUEST_HEADER: fields["request_id"],
        }
        _PROPAGATOR.inject(headers)
        yield headers


@contextmanager
def incoming_request(headers: Mapping[str, str], span_name: str) -> Iterator[None]:
    """Serve one request in a server span: adopt W3C context and opaque IDs.

    Malformed IDs are replaced without echoing the input.

    Args:
        headers: The request's headers.
        span_name: The server span's name, e.g. `speech.http.request`.
    """
    carrier = {key.lower(): value for key, value in headers.items()}
    with (
        correlation_scope(carrier.get(CORRELATION_HEADER), _validated(carrier.get(REQUEST_HEADER))),
        trace.get_tracer(__name__).start_as_current_span(
            span_name, context=_PROPAGATOR.extract(carrier), kind=trace.SpanKind.SERVER
        ) as span,
    ):
        _attributes(span)
        yield
