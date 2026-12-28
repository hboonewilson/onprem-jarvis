"""The service <-> worker wire format: one JSON object per line, validated on read."""

from __future__ import annotations

from pathlib import Path

import pytest

from onprem_jarvis.speech_worker.protocol import (
    Event,
    Op,
    Reply,
    ReplyError,
    Request,
    WorkerProtocolError,
    decode_reply,
    decode_request,
    encode_reply,
    encode_request,
    segment_path,
)


@pytest.mark.parametrize(
    "request_",
    [
        Request(1, "ping"),
        Request(2, "transcribe", {"audio_path": "/w/input.mp4", "language": "en"}),
        Request(3, "synthesize", {"text_path": "/w/t.txt", "output_path": "/w/o.ogg"}),
        Request(3, "cancel"),
    ],
    ids=lambda r: r.op,
)
def test_requests_round_trip(request_: Request) -> None:
    assert decode_request(encode_request(request_)) == request_


@pytest.mark.parametrize(
    "reply",
    [
        Reply(None, ok=True, event="ready", diagnostics={"load_seconds": 9.1}),
        Reply(2, ok=True, text="turn on the lights", diagnostics={"seconds": 0.3}),
        Reply(3, ok=False, error="cancelled"),
        Reply(4, ok=False, error="failed", detail="RuntimeError", fatal=True),
        Reply(5, ok=True, event="segment", segment=0, diagnostics={"render_seconds": 0.4}),
    ],
    ids=lambda r: r.error or r.event or "ok",
)
def test_replies_round_trip(reply: Reply) -> None:
    assert decode_reply(encode_reply(reply)) == reply


def test_encoded_lines_are_single_lines() -> None:
    line = encode_reply(Reply(1, ok=True, text="two\nlines"))

    assert "\n" not in line


@pytest.mark.parametrize(
    "line",
    [
        "not json",
        "[]",
        '{"op": "ping"}',
        '{"id": -1, "op": "ping"}',
        '{"id": true, "op": "ping"}',
        '{"id": 1, "op": "reboot"}',
        '{"id": 1, "op": "transcribe", "audio_path": 5}',
    ],
)
def test_malformed_requests_are_refused(line: str) -> None:
    with pytest.raises(WorkerProtocolError):
        decode_request(line)


@pytest.mark.parametrize(
    "line",
    [
        "",
        '{"ok": true}',
        '{"id": 1, "ok": "yes"}',
        '{"id": 1, "ok": true, "diagnostics": {"x": "slow"}}',
        '{"id": 1, "ok": true, "text": 3}',
        '{"id": 1, "ok": false, "fatal": "no"}',
        '{"id": 1, "ok": true, "event": "reboot"}',
        '{"id": 1, "ok": false, "error": "sulking"}',
        '{"id": 1, "ok": true, "event": "segment", "segment": -1}',
        '{"id": 1, "ok": true, "event": "segment", "segment": 1.5}',
    ],
)
def test_malformed_replies_are_refused(line: str) -> None:
    with pytest.raises(WorkerProtocolError):
        decode_reply(line)


def test_segment_path_numbers_files_beside_the_output() -> None:
    assert segment_path(Path("/w/reply.ogg"), 2) == Path("/w/reply.2.ogg")


def test_decoded_names_are_the_protocol_enums() -> None:
    request = decode_request('{"id": 1, "op": "synthesize"}')
    reply = decode_reply('{"id": 1, "ok": false, "error": "cancelled"}')

    assert request.op is Op.SYNTHESIZE
    assert reply.error is ReplyError.CANCELLED
    assert decode_reply('{"id": null, "ok": true, "event": "ready"}').event is Event.READY
