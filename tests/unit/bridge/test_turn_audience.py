"""Tests for the turn audience: every page watching, and the latest turn's record."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError, HistoryError
from onprem_jarvis.bridge.last_reply import LastReply
from onprem_jarvis.bridge.redaction import REDACTED, Redactor
from onprem_jarvis.bridge.turn_audience import TurnAudience
from onprem_jarvis.bridge.turn_record import TurnRecorder
from onprem_jarvis.protocol import (
    ReplyDelta,
    ReplyDeltaPayload,
    ReplySegment,
    ReplySegmentPayload,
    Status,
    StatusPayload,
    TurnContextPayload,
    TurnPhase,
    TurnRecordPayload,
    decode_audio_frame,
)

from .fake_turn_deps import RecordingSink

SECRET = "gw-token-1234"


class FakeHistory:
    """Records what the audience saves; fails on demand."""

    def __init__(self) -> None:
        self.saved: list[tuple[str, str, str | None, bool]] = []
        self.fail = False

    def save(self, session_key: str, record: TurnRecordPayload) -> None:
        if self.fail:
            raise HistoryError("disk full")
        self.saved.append((session_key, record.turn, record.reply, record.answered))


def audience(last: LastReply | None = None, history: FakeHistory | None = None) -> TurnAudience:
    return TurnAudience(
        Redactor(literals=[SECRET]),
        TurnRecorder(),
        last or LastReply(),
        history=history,
        audio_chunk_bytes=4,
    )


def delta(text: str, turn: str = "t-1") -> ReplyDelta:
    return ReplyDelta(turn=turn, payload=ReplyDeltaPayload(text=text))


async def begin(watchers: TurnAudience, heard: str | None = None) -> None:
    await watchers.turn_began(
        "t-1",
        session="s-1",
        phase=TurnPhase.AGENT_RUNNING,
        label="Thinking…",
        context=TurnContextPayload(),
        heard=heard,
    )


class Greeter:
    """Stands in for a session's `hello.ack`: records what it was handed."""

    def __init__(self, sink: RecordingSink) -> None:
        self.sink = sink
        self.records: list[TurnRecordPayload | None] = []

    async def __call__(self, record: TurnRecordPayload | None) -> None:
        self.records.append(record)
        await self.sink.send("hello.ack")


class GoneSink:
    """A page whose connection has dropped."""

    def __init__(self) -> None:
        self.tries = 0

    async def send(self, frame: str | bytes) -> None:
        self.tries += 1
        raise BrowserDisconnectedError("gone")


def texts(sink: RecordingSink) -> list[Any]:
    return [json.loads(f) for f in sink.frames if isinstance(f, str) and f != "hello.ack"]


def test_with_nobody_watching_a_send_goes_nowhere_but_is_recorded() -> None:
    watchers = audience()

    async def scenario() -> None:
        await begin(watchers)
        await watchers.send(delta("It is "))

    asyncio.run(scenario())

    assert watchers.record is not None
    assert watchers.record.reply == "It is "


def test_a_page_that_joins_is_greeted_with_the_record_then_hears_later_frames() -> None:
    watchers, sink = audience(), RecordingSink()
    greet = Greeter(sink)

    async def scenario() -> None:
        await begin(watchers)
        await watchers.send(delta("It is "))
        await watchers.join(sink, greet)
        await watchers.send(delta("noon."))

    asyncio.run(scenario())

    [record] = greet.records
    assert record is not None and record.reply == "It is "
    assert sink.frames[0] == "hello.ack"
    assert [m["payload"]["text"] for m in texts(sink)] == ["noon."]


def test_a_page_joining_with_no_turn_yet_is_greeted_with_none() -> None:
    watchers, sink = audience(), RecordingSink()
    greet = Greeter(sink)

    asyncio.run(watchers.join(sink, greet))

    assert greet.records == [None]


def test_every_watching_page_hears_each_frame_redacted() -> None:
    watchers, first, second = audience(), RecordingSink(), RecordingSink()

    async def scenario() -> None:
        await watchers.join(first, Greeter(first))
        await watchers.join(second, Greeter(second))
        await watchers.send(delta(f"key {SECRET}"))

    asyncio.run(scenario())

    for sink in (first, second):
        assert [m["payload"]["text"] for m in texts(sink)] == [f"key {REDACTED}"]
    assert watchers.record is None


def test_reply_audio_reaches_every_watching_page() -> None:
    watchers, first, second = audience(), RecordingSink(), RecordingSink()

    async def scenario() -> None:
        await watchers.join(first, Greeter(first))
        await watchers.join(second, Greeter(second))
        audio = watchers.reply_audio("t-1")
        await audio.send_segment(b"OggSabcd")
        await audio.end()

    asyncio.run(scenario())

    for sink in (first, second):
        headers = [decode_audio_frame(f)[0] for f in sink.frames if isinstance(f, bytes)]
        assert [(h.seq, h.final) for h in headers] == [(0, False), (1, False), (2, True)]


def test_a_dropped_page_is_let_go_and_the_others_still_hear(
    logs: pytest.LogCaptureFixture,
) -> None:
    watchers, gone, live = audience(), GoneSink(), RecordingSink()

    async def scenario() -> None:
        await watchers.join(gone, lambda record: asyncio.sleep(0))
        await watchers.join(live, Greeter(live))
        await watchers.send(delta("one"))
        await watchers.send(delta("two"))

    asyncio.run(scenario())

    assert gone.tries == 1
    assert [m["payload"]["text"] for m in texts(live)] == ["one", "two"]
    assert watchers.watching == 1
    assert "bridge.audience.dropped" in logs.messages


def test_a_page_that_leaves_hears_nothing_more(logs: pytest.LogCaptureFixture) -> None:
    watchers, sink = audience(), RecordingSink()

    async def scenario() -> None:
        await watchers.join(sink, Greeter(sink))
        watchers.leave(sink)
        watchers.leave(sink)
        await watchers.send(delta("after"))

    asyncio.run(scenario())

    assert texts(sink) == []
    assert watchers.watching == 0
    assert "bridge.audience.left" in logs.messages


def test_a_frame_sent_while_a_page_is_being_greeted_follows_the_greeting_once() -> None:
    """The record and the live frames never overlap or leave a gap."""
    watchers, sink = audience(), RecordingSink()
    greeting = asyncio.Event()
    records: list[TurnRecordPayload | None] = []

    async def slow_greet(record: TurnRecordPayload | None) -> None:
        records.append(record)
        await greeting.wait()
        await sink.send("hello.ack")

    async def scenario() -> None:
        await begin(watchers)
        joining = asyncio.create_task(watchers.join(sink, slow_greet))
        await asyncio.sleep(0)
        sending = asyncio.create_task(watchers.send(delta("late")))
        await asyncio.sleep(0)
        greeting.set()
        await joining
        await sending

    asyncio.run(scenario())

    [record] = records
    assert record is not None and record.reply is None
    assert sink.frames[0] == "hello.ack"
    assert [m["payload"]["text"] for m in texts(sink)] == ["late"]


def test_a_page_whose_greeting_fails_is_not_joined() -> None:
    watchers = audience()

    async def failing_greet(record: TurnRecordPayload | None) -> None:
        raise BrowserDisconnectedError("gone")

    with pytest.raises(BrowserDisconnectedError):
        asyncio.run(watchers.join(RecordingSink(), failing_greet))

    assert watchers.watching == 0


def test_what_was_typed_is_recorded_redacted() -> None:
    watchers = audience()

    asyncio.run(begin(watchers, heard=f"use {SECRET}"))

    assert watchers.record is not None
    assert watchers.record.heard == f"use {REDACTED}"


def test_status_frames_move_the_record() -> None:
    watchers = audience()

    async def scenario() -> None:
        await begin(watchers)
        idle = StatusPayload(phase=TurnPhase.IDLE, label="Ready")
        await watchers.send(Status(turn="t-1", payload=idle))

    asyncio.run(scenario())

    assert watchers.record is not None
    assert watchers.record.phase is TurnPhase.IDLE


def test_end_of_session_forgets_the_turn() -> None:
    watchers = audience()

    async def scenario() -> None:
        await begin(watchers)
        await watchers.session_ended()

    asyncio.run(scenario())

    assert watchers.record is None


async def speak(watchers: TurnAudience, caption: str, audio: bytes) -> None:
    payload = ReplySegmentPayload(segment=0, text=caption)
    await watchers.send(ReplySegment(turn="t-1", payload=payload))
    await watchers.reply_audio("t-1").send_segment(audio)


def test_the_spoken_reply_is_kept_with_its_redacted_caption() -> None:
    last = LastReply()
    watchers = audience(last)

    async def scenario() -> None:
        await begin(watchers)
        await speak(watchers, f"Key {SECRET}.", b"OggS1")

    asyncio.run(scenario())

    [segment] = last.segments("t-1")
    assert (segment.text, segment.audio) == (f"Key {REDACTED}.", b"OggS1")
    assert watchers.record is not None and watchers.record.spoken == 1


def test_the_reply_is_kept_even_with_nobody_watching() -> None:
    last = LastReply()
    watchers = audience(last)

    async def scenario() -> None:
        await begin(watchers)
        await speak(watchers, "Hi.", b"OggS1")

    asyncio.run(scenario())

    assert len(last.segments("t-1")) == 1


def test_a_new_turn_or_end_of_session_lets_the_kept_reply_go() -> None:
    last = LastReply()
    watchers = audience(last)

    async def scenario() -> None:
        await begin(watchers)
        await speak(watchers, "Hi.", b"OggS1")
        await watchers.session_ended()

    asyncio.run(scenario())

    assert last.segments("t-1") == []


def idle(turn: str = "t-1") -> Status:
    return Status(turn=turn, payload=StatusPayload(phase=TurnPhase.IDLE, label="Ready"))


def test_a_turn_is_saved_to_history_when_it_ends() -> None:
    history = FakeHistory()
    watchers = audience(history=history)

    async def scenario() -> None:
        await begin(watchers, heard="what time is it")
        await watchers.send(delta("Noon."))
        assert history.saved == []
        await watchers.send(idle())

    asyncio.run(scenario())

    assert history.saved == [("s-1", "t-1", "Noon.", False)]


def test_a_turn_replaced_by_the_next_is_saved_first() -> None:
    history = FakeHistory()
    watchers = audience(history=history)

    async def scenario() -> None:
        await begin(watchers, heard="first")
        await watchers.send(delta("Half"))
        await watchers.turn_began(
            "t-2",
            session="s-1",
            phase=TurnPhase.AGENT_RUNNING,
            label="Thinking…",
            context=TurnContextPayload(),
            heard="second",
        )

    asyncio.run(scenario())

    assert history.saved == [("s-1", "t-1", "Half", False)]


def test_the_turn_is_saved_before_end_of_session_forgets_it() -> None:
    history = FakeHistory()
    watchers = audience(history=history)

    async def scenario() -> None:
        await begin(watchers, heard="hi")
        await watchers.session_ended()

    asyncio.run(scenario())

    assert history.saved == [("s-1", "t-1", None, False)]


def test_another_turns_idle_status_saves_nothing() -> None:
    history = FakeHistory()
    watchers = audience(history=history)

    async def scenario() -> None:
        await begin(watchers, heard="hi")
        await watchers.send(idle("t-0"))

    asyncio.run(scenario())

    assert history.saved == []


def test_a_history_failure_is_logged_and_the_turn_goes_on(
    logs: pytest.LogCaptureFixture,
) -> None:
    history = FakeHistory()
    history.fail = True
    watchers, sink = audience(history=history), RecordingSink()

    async def scenario() -> None:
        await watchers.join(sink, Greeter(sink))
        await begin(watchers, heard="hi")
        await watchers.send(idle())

    asyncio.run(scenario())

    assert [m["type"] for m in texts(sink)] == ["status"]
    assert "bridge.history.save.failed" in logs.messages


def test_without_a_history_nothing_is_saved() -> None:
    watchers = audience()

    async def scenario() -> None:
        await begin(watchers, heard="hi")
        await watchers.send(idle())

    asyncio.run(scenario())

    assert watchers.record is not None
