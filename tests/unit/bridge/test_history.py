"""Tests for the turn history: sessions and their finished turns, text only."""

from __future__ import annotations

import asyncio
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from onprem_jarvis.bridge.exceptions import HistoryError
from onprem_jarvis.bridge.history import TurnHistory, sweep_until_stopped
from onprem_jarvis.protocol import (
    AttachmentInfo,
    ErrorPayload,
    TurnContextPayload,
    TurnPhase,
    TurnRecordPayload,
)

START = datetime(2026, 10, 18, 9, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.at = START

    def __call__(self) -> datetime:
        return self.at

    def advance(self, **delta: float) -> None:
        self.at += timedelta(**delta)


def history() -> tuple[TurnHistory, Clock]:
    clock = Clock()
    return TurnHistory(sqlite3.connect(":memory:"), now=clock), clock


def record(turn: str = "t-1", **fields: object) -> TurnRecordPayload:
    base: dict[str, object] = {
        "turn": turn,
        "phase": TurnPhase.IDLE,
        "label": "Ready",
        "heard": f"question {turn}",
        "reply": f"answer {turn}",
        "answered": True,
    }
    return TurnRecordPayload.model_validate({**base, **fields})


def test_an_empty_history_has_no_sessions() -> None:
    store, _ = history()

    assert store.sessions() == []
    assert store.turns("agent:main:voice") is None


def test_a_saved_turn_shows_in_its_session() -> None:
    store, _ = history()
    context = TurnContextPayload(skills=["weather"], files=["/r/a.md"])

    store.save("s-1", record(context=context))

    [turn] = store.turns("s-1") or []
    assert (turn.turn, turn.heard, turn.reply, turn.outcome) == (
        "t-1",
        "question t-1",
        "answer t-1",
        "answered",
    )
    assert turn.context == context
    assert turn.at == START


def test_sessions_are_newest_first_titled_by_their_first_question() -> None:
    store, clock = history()
    store.save("s-1", record("t-1"))
    clock.advance(minutes=5)
    store.save("s-1", record("t-2"))
    clock.advance(minutes=5)
    store.save("s-2", record("t-3"))

    sessions = store.sessions()

    assert [(s.key, s.turns, s.title) for s in sessions] == [
        ("s-2", 1, "question t-3"),
        ("s-1", 2, "question t-1"),
    ]
    assert sessions[1].started_at == START
    assert sessions[1].last_at == START + timedelta(minutes=5)


def test_turns_come_back_in_the_order_they_happened() -> None:
    store, clock = history()
    for turn in ("t-1", "t-2", "t-3"):
        store.save("s-1", record(turn))
        clock.advance(seconds=1)

    assert [t.turn for t in store.turns("s-1") or []] == ["t-1", "t-2", "t-3"]


def test_saving_a_turn_again_updates_it_and_keeps_when_it_happened() -> None:
    store, clock = history()
    store.save("s-1", record(reply="It is", answered=False, phase=TurnPhase.AGENT_RUNNING))
    clock.advance(seconds=30)

    store.save("s-1", record(reply="It is noon."))

    [turn] = store.turns("s-1") or []
    assert (turn.reply, turn.outcome, turn.at) == ("It is noon.", "answered", START)


@pytest.mark.parametrize(
    ("fields", "outcome"),
    [
        ({"reply": "It is", "answered": False}, "interrupted"),
        ({"answered": True, "phase": TurnPhase.SYNTHESIZING}, "answered"),
        ({"reply": "It is", "answered": False, "phase": TurnPhase.AGENT_RUNNING}, "interrupted"),
        (
            {
                "reply": None,
                "answered": False,
                "error": ErrorPayload(code="agent_failed", message="x"),
            },
            "agent_failed",
        ),
    ],
)
def test_each_turn_keeps_how_it_ended(fields: dict[str, object], outcome: str) -> None:
    store, _ = history()

    store.save("s-1", record(**fields))

    [turn] = store.turns("s-1") or []
    assert turn.outcome == outcome


def test_a_turn_nothing_was_heard_for_is_not_saved() -> None:
    store, _ = history()

    store.save("s-1", record(heard=None, reply=None, answered=False))

    assert store.sessions() == []


def test_the_sweep_deletes_sessions_idle_too_long_and_their_turns(
    logs: pytest.LogCaptureFixture,
) -> None:
    store, clock = history()
    store.save("old", record("t-1"))
    clock.advance(days=4)
    store.save("recent", record("t-2"))
    clock.advance(days=2)

    deleted = store.sweep(timedelta(days=5))

    assert deleted == 1
    assert [s.key for s in store.sessions()] == ["recent"]
    assert store.turns("old") is None
    assert "bridge.history.swept" in logs.messages


def test_a_session_used_again_is_not_swept() -> None:
    store, clock = history()
    store.save("s-1", record("t-1"))
    clock.advance(days=4)
    store.save("s-1", record("t-2"))
    clock.advance(days=2)

    assert store.sweep(timedelta(days=5)) == 0


def test_open_creates_a_file_only_its_owner_can_read(tmp_path: Path) -> None:
    path = tmp_path / "history.sqlite3"

    store = TurnHistory.open(path, now=Clock())
    store.save("s-1", record())

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert len(TurnHistory.open(path, now=Clock()).sessions()) == 1


def test_a_database_failure_is_a_history_error() -> None:
    connection = sqlite3.connect(":memory:")
    store = TurnHistory(connection, now=Clock())
    connection.close()

    with pytest.raises(HistoryError, match="history"):
        store.save("s-1", record())


def test_sweeping_until_stopped_sweeps_at_once_and_then_on_a_timer(
    logs: pytest.LogCaptureFixture,
) -> None:
    store, _ = history()
    stop = asyncio.Event()

    async def scenario() -> None:
        sweeping = asyncio.create_task(sweep_until_stopped(store, stop, every_s=0.01))
        while logs.messages.count("bridge.history.swept") < 2:
            await asyncio.sleep(0.005)
        stop.set()
        await asyncio.wait_for(sweeping, timeout=1)

    asyncio.run(scenario())

    assert logs.messages.count("bridge.history.swept") >= 2


def test_a_failed_sweep_is_logged_and_tried_again(logs: pytest.LogCaptureFixture) -> None:
    connection = sqlite3.connect(":memory:")
    store = TurnHistory(connection, now=Clock())
    connection.close()
    stop = asyncio.Event()

    async def scenario() -> None:
        sweeping = asyncio.create_task(sweep_until_stopped(store, stop, every_s=0.01))
        while logs.messages.count("bridge.history.sweep.failed") < 2:
            await asyncio.sleep(0.005)
        stop.set()
        await asyncio.wait_for(sweeping, timeout=1)

    asyncio.run(scenario())


def test_open_where_it_cannot_create_the_file_is_a_history_error(tmp_path: Path) -> None:
    with pytest.raises(HistoryError, match="BRIDGE_STATE_DIR"):
        TurnHistory.open(tmp_path / "missing" / "history.sqlite3", now=Clock())


def test_a_saved_turn_keeps_what_its_attachments_were_called() -> None:
    """A past session must name its uploads, not their ids.

    `context.attachments` holds bridge-issued ids, and the files themselves
    are deleted when the session ends, so the names survive nowhere else.
    """
    store, _ = history()
    context = TurnContextPayload(attachments=["abc123XYZ"])
    named = [AttachmentInfo(id="abc123XYZ", name="Post_chiefs_run.gpx", bytes=9)]

    store.save("s-1", record(context=context, attachments=named))

    [turn] = store.turns("s-1") or []
    assert turn.attachments == named


def test_a_history_written_before_attachments_still_reads() -> None:
    """An existing database has no attachments column; it gains one."""
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE turns (id TEXT PRIMARY KEY, session_key TEXT NOT NULL, "
        "at TEXT NOT NULL, heard TEXT NOT NULL, context TEXT NOT NULL, "
        "reply TEXT, outcome TEXT NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE sessions (key TEXT PRIMARY KEY, started_at TEXT NOT NULL, "
        "last_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO sessions VALUES ('s-1', '2026-10-18T09:00:00+00:00', "
        "'2026-10-18T09:00:00+00:00')"
    )
    connection.execute(
        "INSERT INTO turns VALUES ('t-0', 's-1', '2026-10-18T09:00:00+00:00', "
        "'older', '{}', 'reply', 'answered')"
    )

    store = TurnHistory(connection, now=Clock())

    [turn] = store.turns("s-1") or []
    assert (turn.heard, turn.attachments) == ("older", [])
