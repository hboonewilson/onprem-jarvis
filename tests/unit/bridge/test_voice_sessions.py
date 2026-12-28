"""End session starts a fresh agent conversation under a new session key.

The old conversation stays on the gateway under its old key, so it is kept.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from onprem_jarvis.bridge.voice_sessions import VoiceSessions

BASE = "agent:main:voice"
NOON = datetime(2026, 10, 16, 12, 0, 0, tzinfo=UTC)


def at(*moments: datetime) -> object:
    times = iter(moments)
    return lambda: next(times)


def test_first_run_uses_the_configured_key(tmp_path: Path) -> None:
    assert VoiceSessions(BASE, tmp_path / "s.json").current == BASE


def test_rotate_moves_to_a_new_key_derived_from_the_configured_one(tmp_path: Path) -> None:
    sessions = VoiceSessions(BASE, tmp_path / "s.json", clock=at(NOON))

    key = sessions.rotate()

    assert key == "agent:main:voice-20261016-120000"
    assert sessions.current == key


def test_rotate_twice_in_one_second_still_gives_distinct_keys(tmp_path: Path) -> None:
    sessions = VoiceSessions(BASE, tmp_path / "s.json", clock=at(NOON, NOON, NOON))

    keys = [sessions.rotate() for _ in range(3)]

    assert keys == [
        "agent:main:voice-20261016-120000",
        "agent:main:voice-20261016-120000-2",
        "agent:main:voice-20261016-120000-3",
    ]


def test_the_current_key_survives_a_restart(tmp_path: Path) -> None:
    state = tmp_path / "s.json"
    key = VoiceSessions(BASE, state, clock=at(NOON)).rotate()

    assert VoiceSessions(BASE, state).current == key


def test_a_saved_key_for_another_configured_key_is_ignored(tmp_path: Path) -> None:
    """Changing OPENCLAW_SESSION_KEY must not leave the bridge on the old one."""
    state = tmp_path / "s.json"
    state.write_text(json.dumps({"key": "agent:other:voice-20261016-120000"}))

    assert VoiceSessions(BASE, state).current == BASE


@pytest.mark.parametrize("body", ["not json", "[]", '{"key": 3}'])
def test_an_unreadable_state_file_falls_back_to_the_configured_key(
    tmp_path: Path, body: str
) -> None:
    state = tmp_path / "s.json"
    state.write_text(body)

    assert VoiceSessions(BASE, state).current == BASE


def test_without_a_state_file_rotation_still_works_in_memory() -> None:
    sessions = VoiceSessions(BASE, None, clock=at(NOON))

    assert sessions.rotate() == sessions.current != BASE


def test_a_failed_save_keeps_the_new_key_in_memory(tmp_path: Path) -> None:
    """A read-only state directory loses the key on restart, not the reset."""
    state = tmp_path / "missing-dir" / "s.json"
    sessions = VoiceSessions(BASE, state, clock=at(NOON))

    key = sessions.rotate()

    assert sessions.current == key
    assert not state.exists()
