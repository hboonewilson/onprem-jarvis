"""The `client.log` message: browser diagnostics that are bounded and content-free.

Whatever the page sends ends up in the bridge log, so the shape itself keeps
free text out: short scalar values from a small character set, a capped number
of fields, and event names in the house `noun.verb` style.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import (
    MAX_CLIENT_LOG_FIELDS,
    PROTOCOL_VERSION,
    ClientLog,
    ClientLogLevel,
    ClientLogPayload,
    Hello,
    HelloPayload,
    MessageType,
    parse,
    serialize,
)


def _numbered(count: int) -> dict[str, int]:
    """`count` distinct fields with legal names: a key takes no digits."""
    return {chr(ord("a") + i): i for i in range(count)}


def client_log(**payload: Any) -> str:
    body = {"event": "player.playback.failed", "level": "error", **payload}
    return serialize(ClientLog(turn="t-1", payload=ClientLogPayload.model_validate(body)))


def test_client_log_round_trips_with_scalar_fields() -> None:
    message = ClientLog(
        turn="t-1",
        payload=ClientLogPayload(
            event="player.playback.failed",
            level=ClientLogLevel.ERROR,
            fields={"error": "NotAllowedError", "bytes": 25500, "final": True},
        ),
    )

    assert parse(serialize(message)) == message
    assert message.type is MessageType.CLIENT_LOG


def test_client_log_fields_default_to_none() -> None:
    message = parse(
        f'{{"v": {PROTOCOL_VERSION}, "type": "client.log", '
        f'"payload": {{"event": "player.unlock.failed", "level": "warn"}}}}'
    )

    assert isinstance(message, ClientLog)
    assert message.payload.fields == {}


def test_a_mime_type_is_an_acceptable_value() -> None:
    parse(client_log(fields={"mime": "audio/mp4; codecs=mp4a.40.2"}))


def test_an_event_may_fill_the_whole_field_cap() -> None:
    """`mic.recording.stopped` filled the old cap of eight on its own."""
    message = parse(client_log(fields=_numbered(MAX_CLIENT_LOG_FIELDS)))

    assert isinstance(message, ClientLog)
    assert len(message.payload.fields) == MAX_CLIENT_LOG_FIELDS


@pytest.mark.parametrize(
    "payload",
    [
        {"event": "Player Failed"},
        {"event": "failed"},
        {"event": "a." * 40 + "b"},
        {"level": "debug"},
        {"fields": _numbered(MAX_CLIENT_LOG_FIELDS + 1)},
        {"fields": {"Error": "x"}},
        {"fields": {"error": "x" * 65}},
        {"fields": {"error": "line\nbreak"}},
        {"fields": {"error": "<b>hi</b>"}},
        {"fields": {"error": 1.5}},
        {"fields": {"error": {"nested": 1}}},
        {"fields": {"error": None}},
    ],
    ids=lambda p: next(iter(p.items()))[0] + ":" + repr(next(iter(p.values())))[:20],
)
def test_client_log_rejects_anything_that_could_carry_free_text(payload: dict[str, Any]) -> None:
    body = {"event": "player.playback.failed", "level": "error", **payload}
    raw = f'{{"v": {PROTOCOL_VERSION}, "type": "client.log", "payload": {json.dumps(body)}}}'

    with pytest.raises(ProtocolError):
        parse(raw)


def test_envelope_version_is_the_protocol_version() -> None:
    assert Hello(payload=HelloPayload(v=PROTOCOL_VERSION)).v == PROTOCOL_VERSION


def test_a_version_one_frame_is_refused_after_the_client_log_bump() -> None:
    with pytest.raises(ProtocolError):
        parse('{"v": 1, "type": "hello", "payload": {"v": 1}}')
