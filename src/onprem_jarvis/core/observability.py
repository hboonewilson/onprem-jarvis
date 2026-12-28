"""Logging, tracing and metrics — configured here and nowhere else.

Code must be legible to the next agent debugging it. If a failure cannot be
diagnosed from logs and traces alone, the code is not done.

Usage:

```python
configure(service_name="onprem_jarvis.bridge")
logger = get_logger(__name__)


@traced
def run(text: str) -> str:
    logger.info("turn.run.started", extra={"chars": len(text)})
```

`log_file` adds a second, durable destination for the same JSON lines
(`core.log_sink`). Modules must never call `logging.basicConfig`, create
exporters, or `print()`.
"""

from __future__ import annotations

import functools
import inspect
import json
import logging
import os
import sys
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any, ParamSpec, TypeVar, cast

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, MetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import StatusCode

from onprem_jarvis.core.correlation import correlation_fields
from onprem_jarvis.core.log_sink import LogFileSettings, build_file_handler

P = ParamSpec("P")
R = TypeVar("R")

_LOGGER_NAME_ROOT = "onprem_jarvis"
_DURATION_HISTOGRAM = "operation.duration"

_configured = False
_service_name = "onprem_jarvis"

#: Record attributes that `logging` sets itself; anything else is a caller field.
_RESERVED_RECORD_KEYS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {
    "message",
    "asctime",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    """Renders a log record as one line of JSON, with trace correlation.

    Every line carries `trace_id` and `span_id` when a span is active, so logs
    join to traces without the caller passing anything.
    """

    def format(self, record: logging.LogRecord) -> str:
        """Serialize `record` as a single JSON object."""
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "event": record.getMessage(),
            "logger": record.name,
        }

        span_context = trace.get_current_span().get_span_context()
        if span_context.is_valid:
            payload["trace_id"] = format(span_context.trace_id, "032x")
            payload["span_id"] = format(span_context.span_id, "016x")

        payload.update(correlation_fields())

        for key, value in record.__dict__.items():
            if key not in _RESERVED_RECORD_KEYS:
                payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str, separators=(",", ":"))


def configure(
    service_name: str,
    *,
    level: str | int = "INFO",
    otlp_endpoint: str | None = None,
    span_exporter: SpanExporter | None = None,
    metric_reader: MetricReader | None = None,
    log_file: LogFileSettings | None = None,
) -> None:
    """Install JSON logging, tracing and metrics for this process.

    Idempotent: later calls are ignored, so importing a module cannot silently
    reconfigure a running service.

    Args:
        service_name: Identifies this process in traces, e.g. `onprem_jarvis.bridge`.
        level: Root log level for the `onprem_jarvis` logger tree.
        otlp_endpoint: OTLP/HTTP collector URL. Defaults to
            `OTEL_EXPORTER_OTLP_ENDPOINT`. Spans are dropped when unset, which
            is the normal case in development.
        span_exporter: Exporter to use instead of OTLP. Tests pass an in-memory
            exporter here to assert on spans.
        metric_reader: Reader to use instead of the default. Tests pass an
            in-memory reader here to assert on metrics.
        log_file: Where to write a durable second copy of the same JSON
            lines (`core.log_sink`). `None`, the default, logs to the
            stream alone.
    """
    global _configured, _service_name
    if _configured:
        return

    _service_name = service_name
    resource = Resource.create({SERVICE_NAME: service_name})
    _install_tracing(resource, otlp_endpoint, span_exporter)
    _install_metrics(resource, metric_reader)
    _install_logging(level, log_file)
    _configured = True


def _install_tracing(
    resource: Resource, otlp_endpoint: str | None, span_exporter: SpanExporter | None
) -> None:
    """Spans go to `span_exporter`, else to the OTLP endpoint, else nowhere."""
    tracer_provider = TracerProvider(resource=resource)
    endpoint = otlp_endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if span_exporter is not None:
        tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    elif endpoint:
        tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(tracer_provider)


def _install_metrics(resource: Resource, metric_reader: MetricReader | None) -> None:
    readers = [metric_reader] if metric_reader is not None else [InMemoryMetricReader()]
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=readers))


def _install_logging(level: str | int, log_file: LogFileSettings | None) -> None:
    """JSON lines on stderr for the `onprem_jarvis` tree, which does not propagate.

    When `log_file` is set the same lines also go to that file, which lives on
    the host and so survives the container. The stream handler is never
    replaced: `docker logs` keeps working exactly as it did.
    """
    formatter = JsonFormatter()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(formatter)
    handlers: list[logging.Handler] = [handler]
    if log_file is not None:
        handlers.append(build_file_handler(log_file, formatter))
    root = logging.getLogger(_LOGGER_NAME_ROOT)
    root.handlers = handlers
    root.setLevel(level)
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return the logger for a module.

    Args:
        name: Always pass `__name__`.

    Returns:
        A logger under the `onprem_jarvis` tree, so it inherits the JSON handler.
    """
    suffix = name if name.startswith(_LOGGER_NAME_ROOT) else f"{_LOGGER_NAME_ROOT}.{name}"
    return logging.getLogger(suffix)


def _span_name(func: Callable[..., Any], args: tuple[Any, ...]) -> str:
    """Build `<module>.<Class>.<method>` for a span, omitting the class when free."""
    module = (func.__module__ or "").removeprefix("onprem_jarvis.")
    if args and hasattr(args[0], "__class__") and func.__qualname__.count(".") >= 1:
        return f"{module}.{args[0].__class__.__name__}.{func.__name__}"
    return f"{module}.{func.__name__}"


def _record(span: trace.Span, name: str, started: float, error: BaseException | None) -> None:
    """Attach duration and outcome to `span` and to the duration histogram."""
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    span.set_attribute("duration_ms", elapsed_ms)
    if error is None:
        span.set_status(StatusCode.OK)
    else:
        span.set_status(StatusCode.ERROR, str(error))
        span.set_attribute("exception.type", type(error).__name__)
        span.record_exception(error)

    histogram = metrics.get_meter(_service_name).create_histogram(
        _DURATION_HISTOGRAM, unit="ms", description="Duration of a traced operation"
    )
    histogram.record(
        elapsed_ms,
        {"operation": name, "outcome": "error" if error else "ok"},
    )


def traced(func: Callable[P, R]) -> Callable[P, R]:
    """Trace sync, async and streamed work, recording duration and outcome.
    Args:
        func: The callable to wrap.
    Returns:
        The wrapped callable, with the same signature.
    """
    if inspect.isasyncgenfunction(func):
        return _trace_stream(cast(Callable[P, R], func))
    if inspect.iscoroutinefunction(func):

        @functools.wraps(func)
        async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
            with _operation(func, args):
                return await func(*args, **kwargs)

        return cast(Callable[P, R], async_wrapper)

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with _operation(func, args):
            return func(*args, **kwargs)

    return wrapper


def _trace_stream(func: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(func)
    async def generate(*args: P.args, **kwargs: P.kwargs) -> AsyncIterator[Any]:
        with _operation(func, args):
            stream = cast(AsyncGenerator[Any, None], func(*args, **kwargs))
            try:
                async for item in stream:
                    yield item
            finally:
                await stream.aclose()

    return cast(Callable[P, R], generate)


@contextmanager
def _operation(func: Callable[..., Any], args: tuple[Any, ...]) -> Iterator[None]:
    """One traced call: a span named for `func`, with its duration and outcome recorded."""
    name = _span_name(func, args)
    started = time.perf_counter()
    with trace.get_tracer(_service_name).start_as_current_span(name) as span:
        try:
            yield
        except BaseException as error:
            _record(span, name, started, error)
            raise
        _record(span, name, started, None)


def reset_for_tests() -> None:
    """Allow `configure` to run again. Tests only."""
    global _configured
    _configured = False


def redact(value: str, *, keep: int = 4) -> str:
    """Shorten a sensitive string so it can be logged as an identifier.

    Never log secrets, tokens or raw payloads. Log a redaction or a size.

    Args:
        value: The sensitive string.
        keep: How many trailing characters to keep.

    Returns:
        A string such as `***abcd`, or `***` when `value` is too short.
    """
    if len(value) <= keep:
        return "***"
    return f"***{value[-keep:]}"


def log_fields(**fields: Any) -> Mapping[str, Any]:
    """Build the `extra` mapping for a log call.

    Exists so callers write `logger.info("event", extra=log_fields(turn=t))`
    and get a type-checked call rather than an untyped dict literal.
    """
    return {**correlation_fields(), **fields}
