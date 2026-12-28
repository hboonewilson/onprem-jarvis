"""Tests for `onprem_jarvis.speech.body_limit`, the Content-Length pre-check."""

from __future__ import annotations

import asyncio

import pytest
from starlette.types import Message, Receive, Scope, Send

from onprem_jarvis.speech.body_limit import BodyLimit

PATH = "/v1/audio/transcriptions"
LIMIT = 1000
LIMITS = {PATH: LIMIT}


class _Recorder:
    """An inner app that records being called, and a `receive` that must not be."""

    def __init__(self) -> None:
        self.calls = 0
        self.sent: list[Message] = []

    async def app(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.calls += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    async def receive(self) -> Message:
        raise AssertionError("the body must not be read before the limit is checked")

    async def send(self, message: Message) -> None:
        self.sent.append(message)

    @property
    def status(self) -> int:
        return int(self.sent[0]["status"])

    @property
    def body(self) -> bytes:
        return b"".join(m.get("body", b"") for m in self.sent[1:])


def _scope(path: str = PATH, headers: list[tuple[bytes, bytes]] | None = None) -> Scope:
    return {"type": "http", "method": "POST", "path": path, "headers": headers or []}


def _call(scope: Scope, limits: dict[str, int] = LIMITS) -> _Recorder:
    recorder = _Recorder()
    asyncio.run(BodyLimit(recorder.app, limits)(scope, recorder.receive, recorder.send))
    return recorder


def test_a_declared_body_over_the_limit_is_refused_before_the_body_is_read() -> None:
    headers = [(b"content-length", str(LIMIT + 1).encode())]

    recorder = _call(_scope(headers=headers))

    assert recorder.status == 413
    assert recorder.calls == 0


def test_a_refusal_reports_the_structured_too_large_error() -> None:
    headers = [(b"content-length", b"999999")]

    recorder = _call(_scope(headers=headers))

    assert b'"code":"request_too_large"' in recorder.body.replace(b", ", b",")
    assert b"999999" in recorder.body


def test_a_declared_body_at_the_limit_is_served() -> None:
    headers = [(b"content-length", str(LIMIT).encode())]

    recorder = _call(_scope(headers=headers))

    assert (recorder.status, recorder.calls) == (200, 1)


def test_a_body_without_a_content_length_is_served_so_the_backstop_decides() -> None:
    """A chunked request declares no length; the post-buffer check still caps it."""
    recorder = _call(_scope())

    assert (recorder.status, recorder.calls) == (200, 1)


@pytest.mark.parametrize("declared", [b"", b"nope", b"-1", b"12 34"])
def test_an_unparsable_content_length_is_left_to_the_server_and_the_backstop(
    declared: bytes,
) -> None:
    recorder = _call(_scope(headers=[(b"content-length", declared)]))

    assert (recorder.status, recorder.calls) == (200, 1)


def test_a_path_with_no_limit_is_served_whatever_it_declares() -> None:
    headers = [(b"content-length", b"999999")]

    recorder = _call(_scope(path="/health", headers=headers))

    assert (recorder.status, recorder.calls) == (200, 1)


def test_a_refusal_logs_the_declared_size_and_the_limit(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    headers = [(b"content-length", b"4096")]

    _call(_scope(headers=headers))

    (rejected,) = [r for r in speech_logs.records if r.getMessage() == "speech.body.oversized"]
    assert (rejected.__dict__["declared_bytes"], rejected.__dict__["limit_bytes"]) == (4096, LIMIT)


def test_a_lifespan_scope_passes_straight_through() -> None:
    recorder = _Recorder()

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        recorder.calls += 1

    asyncio.run(BodyLimit(inner, LIMITS)({"type": "lifespan"}, recorder.receive, recorder.send))

    assert recorder.calls == 1
