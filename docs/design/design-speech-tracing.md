# Speech request traceability

Built by `docs/plans/completed/plan-speech-routing-optimization.md`, layer 1.

## Identity across boundaries

Each bridge turn's timeline owns a random 32-character hexadecimal
`correlation_id`, independent of browser-provided turn text. Its background
task inherits that identity. Every STT or TTS HTTP operation generates a new
`request_id` and sends both IDs as `x-jarvis-correlation-id` and
`x-jarvis-request-id`, along with W3C `traceparent`/`tracestate` context.
No baggage or user content is propagated as tracing metadata.

The speech service adopts valid context before authentication and keeps it
active through response streaming, thread work and disconnect/cancellation.
It returns the two IDs in response headers. Missing, malformed, all-zero or
non-hexadecimal IDs are replaced locally; arbitrary incoming strings are
never echoed as diagnostic IDs. IDs are correlation metadata, not authority.
The bearer token gate is unchanged.

`core/correlation.py` owns propagation and task-local metadata. JSON logging
adds that metadata automatically; `log_fields` snapshots it on records used
by tests and handlers. Observability setup and exporters remain solely in
`core/observability.py`. The tracing decorator measures async generators over
their whole iteration, including exceptions and cancellation.

`bridge/speech_http.py` owns one operation's span and headers. It never mutates
the headers shared by concurrent calls. The speech service uses plain ASGI
middleware, preserving response streaming and `is_disconnected` behavior.
It observes forwarded disconnect messages without reading additional input,
and logs early closure as `disconnected` only when final delivery was incomplete.
Normal closure after complete delivery remains `ok`. HTTP delivery ending
does not imply that a background GPU render has ended.

The HTTP context is copied into blocking work by the existing
`asyncio.to_thread` boundary. `speech.worker.request.started` records
`request_id`, `correlation_id`, `worker_request_id`, operation and queue wait.
Completion, per-segment diagnostics and cancellation carry the HTTP identity.
The torch subprocess retains its existing lightweight protocol and sequential
worker IDs: the service logs map those IDs to HTTP requests without adding
OTel or application-layer imports to the worker.

## Reading the evidence

1. Find `bridge.turn.timeline` for the browser turn and read `correlation_id`.
2. Find `bridge.speech.request.started` under that ID; each operation has its
   own `request_id` and client span.
3. Use the request ID to find speech HTTP, worker, segment and outcome events.
   The shared trace ID connects client and server spans; span IDs differ.
4. Use `worker_request_id` only within that worker lifetime. It restarts at 1
   after a worker restart and is not a global identifier.

The latency report matches modern synthesis diagnostics by correlation ID
without depending on synchronized clocks. A missing or ambiguous match stays
missing/ambiguous, rather than borrowing another call's diagnostics. Historical
records without correlation IDs can still use a uniquely matching timestamp
window, explicitly reported as `legacy_time`. Multiple synthesis completions
under one correlation ID are currently labelled ambiguous: future pipelined
multi-request synthesis must extend the report before rollout.

## Export and verification

Spans are exported only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, and neither
example env file sets it, so the default is still to drop every span.
`docker compose --profile tracing up -d` runs a collector and a Jaeger UI to
point it at (`deploy/tracing/RUNBOOK.md`, added 2026-11-29). Structured logs
carry the IDs regardless, and tests use in-memory span exporters.

The browser creates no spans, so a trace begins at the bridge. A client-side
fault is visible only in the `bridge.client.*` log lines
(`web/core/diagnostics.js`), which is why the microphone's own level is logged
there (`web/core/level.js`).

Tests cover W3C parentage, opaque ID validation, per-turn/request uniqueness,
thread propagation, overlapping requests, cancellation, exact joins with
clock skew, legacy ambiguity and streaming spans.
