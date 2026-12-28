"""Tests for the history API: past sessions and their turns, as JSON."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

import pytest

from onprem_jarvis.bridge.exceptions import HistoryError
from onprem_jarvis.bridge.history import TurnHistory
from onprem_jarvis.bridge.history_api import HistoryApi
from onprem_jarvis.bridge.voice_sessions import VoiceSessions
from onprem_jarvis.protocol import TurnPhase, TurnRecordPayload

CURRENT = "agent:main:voice"
AT = datetime(2026, 10, 18, 9, 0, tzinfo=UTC)


def api(*saved: tuple[str, str]) -> HistoryApi:
    history = TurnHistory(sqlite3.connect(":memory:"), now=lambda: AT)
    for session, turn in saved:
        record = TurnRecordPayload(
            turn=turn,
            phase=TurnPhase.IDLE,
            label="Ready",
            heard=f"q {turn}",
            reply="a",
            answered=True,
        )
        history.save(session, record)
    return HistoryApi(history, VoiceSessions(CURRENT, None))


def body(answer: Any) -> Any:
    assert answer is not None
    return json.loads(answer.body)


def test_paths_outside_the_api_are_not_answered() -> None:
    assert api().answer("/index.html") is None


def test_sessions_lists_every_session_and_names_the_current_one() -> None:
    answer = api((CURRENT, "t-1"), ("agent:main:voice-20261017-120000", "t-0")).answer(
        "/api/sessions"
    )

    assert answer is not None and answer.status is HTTPStatus.OK
    sessions = body(answer)
    assert sessions["current"] == CURRENT
    assert {s["key"] for s in sessions["sessions"]} == {CURRENT, "agent:main:voice-20261017-120000"}
    first = sessions["sessions"][0]
    assert set(first) == {"key", "started_at", "last_at", "turns", "title"}


def test_a_sessions_turns_come_back_in_order() -> None:
    answer = api((CURRENT, "t-1"), (CURRENT, "t-2")).answer(f"/api/sessions/{CURRENT}/turns")

    turns = body(answer)
    assert turns["key"] == CURRENT
    assert [t["turn"] for t in turns["turns"]] == ["t-1", "t-2"]
    assert turns["turns"][0]["heard"] == "q t-1"
    assert turns["turns"][0]["outcome"] == "answered"
    assert turns["turns"][0]["at"] == "2026-10-18T09:00:00Z"


def test_the_current_session_with_no_turns_yet_is_empty_not_missing() -> None:
    answer = api().answer(f"/api/sessions/{CURRENT}/turns")

    assert answer is not None and answer.status is HTTPStatus.OK
    assert body(answer)["turns"] == []


def test_a_session_not_kept_is_not_found() -> None:
    answer = api().answer("/api/sessions/agent:main:voice-old/turns")

    assert answer is not None and answer.status is HTTPStatus.NOT_FOUND
    assert "error" in body(answer)


@pytest.mark.parametrize("path", ["/api/", "/api/nope", "/api/sessions/x", "/api/sessions//turns"])
def test_other_api_paths_are_not_found(path: str) -> None:
    answer = api().answer(path)

    assert answer is not None and answer.status is HTTPStatus.NOT_FOUND


class BrokenHistory:
    def sessions(self) -> Any:
        raise HistoryError("disk gone")

    def turns(self, session_key: str) -> Any:
        raise HistoryError("disk gone")


def test_a_history_failure_is_unavailable_and_logged(logs: pytest.LogCaptureFixture) -> None:
    broken = HistoryApi(BrokenHistory(), VoiceSessions(CURRENT, None))

    answer = broken.answer("/api/sessions")

    assert answer is not None and answer.status is HTTPStatus.SERVICE_UNAVAILABLE
    assert "bridge.history.api.failed" in logs.messages
