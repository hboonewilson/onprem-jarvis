"""Tests for the browser-bound channel: redaction, serialization, audio framing."""

from __future__ import annotations

import asyncio
import json

import pytest

from onprem_jarvis.bridge.channel import BrowserChannel
from onprem_jarvis.bridge.redaction import REDACTED, Redactor
from onprem_jarvis.protocol import (
    AudioHeader,
    ReplyFinal,
    ReplyFinalPayload,
    SkillInfo,
    Skills,
    SkillsPayload,
    Status,
    StatusPayload,
    TurnPhase,
    decode_audio_frame,
)

from .fake_turn_deps import RecordingSink


def test_send_redacts_every_payload_string() -> None:
    sink = RecordingSink()
    channel = BrowserChannel(sink, Redactor(literals=["gw-token-1234"]))
    message = ReplyFinal(turn="t-1", payload=ReplyFinalPayload(text="token gw-token-1234 here"))

    asyncio.run(channel.send(message))

    body = json.loads(sink.frames[0])
    assert body["type"] == "reply.final"
    assert body["turn"] == "t-1"
    assert body["payload"]["text"] == f"token {REDACTED} here"


def test_send_redacts_strings_nested_in_lists_of_models() -> None:
    sink = RecordingSink()
    channel = BrowserChannel(sink, Redactor(literals=["gw-token-1234"]))
    info = SkillInfo(name="leaky", description="uses gw-token-1234")

    asyncio.run(channel.send(Skills(payload=SkillsPayload(skills=[info]))))

    body = json.loads(sink.frames[0])
    assert body["payload"]["skills"] == [{"name": "leaky", "description": f"uses {REDACTED}"}]


def test_send_keeps_enum_fields_intact() -> None:
    sink = RecordingSink()
    channel = BrowserChannel(sink, Redactor())
    message = Status(payload=StatusPayload(phase=TurnPhase.AGENT_RUNNING, label="Thinking"))

    asyncio.run(channel.send(message))

    assert json.loads(sink.frames[0])["payload"] == {"phase": "agent_running", "label": "Thinking"}


def decoded(sink: RecordingSink) -> list[tuple[AudioHeader, bytes]]:
    return [decode_audio_frame(f) for f in sink.frames if isinstance(f, bytes)]


def test_reply_segment_is_chunked_with_its_index_and_final_on_its_last_chunk(
    reply_ogg: bytes,
) -> None:
    sink = RecordingSink()
    audio = BrowserChannel(sink, Redactor(), audio_chunk_bytes=100).reply_audio("t-1")

    count = asyncio.run(audio.send_segment(reply_ogg))

    frames = decoded(sink)
    assert count == len(frames) == -(-len(reply_ogg) // 100)
    assert [h.seq for h, _ in frames] == list(range(count))
    assert {(h.turn, h.segment, h.final) for h, _ in frames} == {("t-1", 0, False)}
    assert [h.segment_final for h, _ in frames] == [False] * (count - 1) + [True]
    assert b"".join(p for _, p in frames) == reply_ogg


def test_later_segments_continue_the_seq_and_count_up() -> None:
    sink = RecordingSink()
    audio = BrowserChannel(sink, Redactor(), audio_chunk_bytes=4).reply_audio("t-1")

    async def scenario() -> None:
        await audio.send_segment(b"OggS-one")
        await audio.send_segment(b"OggS")

    asyncio.run(scenario())

    assert [(h.seq, h.segment, h.segment_final) for h, _ in decoded(sink)] == [
        (0, 0, False),
        (1, 0, True),
        (2, 1, True),
    ]
    assert audio.segments == 2


def test_end_sends_one_final_frame_without_a_segment_or_audio() -> None:
    sink = RecordingSink()
    audio = BrowserChannel(sink, Redactor()).reply_audio("t-1")

    async def scenario() -> None:
        await audio.send_segment(b"OggS")
        await audio.end()

    asyncio.run(scenario())

    header, payload = decoded(sink)[-1]
    assert (header.seq, header.final, header.segment, payload) == (1, True, None, b"")


def test_an_empty_segment_is_refused() -> None:
    audio = BrowserChannel(RecordingSink(), Redactor()).reply_audio("t-1")

    with pytest.raises(ValueError, match="empty"):
        asyncio.run(audio.send_segment(b""))
