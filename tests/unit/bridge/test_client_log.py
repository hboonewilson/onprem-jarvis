"""The bridge side of `client.log`: what reaches the log, and how much of it."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import pytest

from onprem_jarvis.bridge.client_log import (
    ALLOWED_FIELDS,
    IDENTITY_FIELDS,
    MAX_EVENTS,
    WINDOW_S,
    ClientLogRelay,
)
from onprem_jarvis.protocol import (
    MAX_CLIENT_LOG_FIELDS,
    PROTOCOL_VERSION,
    ClientLog,
    ClientLogLevel,
    ClientLogPayload,
    HelloPayload,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def message(
    event: str = "player.playback.failed",
    level: ClientLogLevel = ClientLogLevel.ERROR,
    **fields: Any,
) -> ClientLog:
    payload = ClientLogPayload(event=event, level=level, fields=fields)
    return ClientLog(turn="t-1", payload=payload)


def records(logs: pytest.LogCaptureFixture, prefix: str) -> list[logging.LogRecord]:
    return [r for r in logs.records if r.getMessage().startswith(prefix)]


def test_event_is_logged_under_bridge_client_with_its_level_and_turn(
    logs: pytest.LogCaptureFixture,
) -> None:
    ClientLogRelay().record(message(error="NotAllowedError", bytes=25500))

    [record] = records(logs, "bridge.client.player.playback.failed")
    assert record.levelno == logging.ERROR
    assert record.__dict__["turn"] == "t-1"
    assert record.__dict__["error"] == "NotAllowedError"
    assert record.__dict__["bytes"] == 25500


@pytest.mark.parametrize(
    ("level", "expected"),
    [(ClientLogLevel.INFO, logging.INFO), (ClientLogLevel.WARN, logging.WARNING)],
)
def test_browser_levels_map_to_logging_levels(
    logs: pytest.LogCaptureFixture, level: ClientLogLevel, expected: int
) -> None:
    ClientLogRelay().record(message(level=level))

    assert records(logs, "bridge.client.")[0].levelno == expected


def test_mic_and_page_fields_reach_the_log(logs: pytest.LogCaptureFixture) -> None:
    event = message("mic.recording.stopped", ClientLogLevel.INFO, ms=5200, muted=True, hides=2)

    ClientLogRelay().record(event)

    [record] = records(logs, "bridge.client.mic.recording.stopped")
    assert (record.__dict__["ms"], record.__dict__["muted"], record.__dict__["hides"]) == (
        5200,
        True,
        2,
    )


def test_reply_segment_playback_fields_reach_the_log(logs: pytest.LogCaptureFixture) -> None:
    ClientLogRelay().record(
        message("player.segment.waited", ClientLogLevel.INFO, segment=2, ms=850)
    )
    ClientLogRelay().record(message("player.reply.finished", ClientLogLevel.INFO, segments=3))

    [waited] = records(logs, "bridge.client.player.segment.waited")
    [finished] = records(logs, "bridge.client.player.reply.finished")
    assert (waited.__dict__["segment"], waited.__dict__["ms"]) == (2, 850)
    assert finished.__dict__["segments"] == 3


def test_a_turns_context_counts_reach_the_log(logs: pytest.LogCaptureFixture) -> None:
    """How many skills and files rode along: counts, never names or paths."""
    ClientLogRelay().record(
        message("app.turn.started", ClientLogLevel.INFO, mode="text", skills=1, files=2)
    )

    [started] = records(logs, "bridge.client.app.turn.started")
    assert (started.__dict__["skills"], started.__dict__["files"]) == (1, 2)


def test_fields_outside_the_allowlist_are_dropped_and_counted(
    logs: pytest.LogCaptureFixture,
) -> None:
    ClientLogRelay().record(message(error="NotAllowedError", email="someone"))

    [record] = records(logs, "bridge.client.player")
    assert "email" not in record.__dict__
    assert record.__dict__["dropped_fields"] == 1


def test_a_user_action_reaches_the_log_with_its_tap_fields(
    logs: pytest.LogCaptureFixture,
) -> None:
    """What the user meant by a tap: the action it resolved to, and a refusal."""
    ClientLogRelay().record(
        message("ui.main.tapped", ClientLogLevel.INFO, action="talk", disabled=True)
    )

    [record] = records(logs, "bridge.client.ui.main.tapped")
    assert (record.__dict__["action"], record.__dict__["disabled"]) == ("talk", True)


def test_a_typed_message_reaches_the_log_as_a_length(logs: pytest.LogCaptureFixture) -> None:
    ClientLogRelay().record(message("ui.text.sent", ClientLogLevel.INFO, chars=16, text="secret"))

    [record] = records(logs, "bridge.client.ui.text.sent")
    assert record.__dict__["chars"] == 16
    assert "text" not in record.__dict__


def test_the_default_limit_holds_a_busy_minute_of_taps_and_turns(
    logs: pytest.LogCaptureFixture,
) -> None:
    """A working minute must not be truncated: taps now ship as well as turns."""
    assert (MAX_EVENTS, WINDOW_S) == (120, 60.0)
    relay = ClientLogRelay(clock=FakeClock())

    for _ in range(MAX_EVENTS):
        relay.record(message("ui.main.tapped", ClientLogLevel.INFO))

    assert len(records(logs, "bridge.client.ui.main.tapped")) == MAX_EVENTS
    assert records(logs, "bridge.client.log.throttled") == []


def test_the_default_limit_warns_once_when_a_flood_passes_it(
    logs: pytest.LogCaptureFixture,
) -> None:
    """The warning is the only sign we are over the limit, so it must fire."""
    relay = ClientLogRelay(clock=FakeClock())

    for _ in range(MAX_EVENTS + 10):
        relay.record(message("ui.main.tapped", ClientLogLevel.INFO))

    assert len(records(logs, "bridge.client.ui.main.tapped")) == MAX_EVENTS
    [warning] = records(logs, "bridge.client.log.throttled")
    assert warning.__dict__["max_events"] == MAX_EVENTS


def test_events_past_the_rate_limit_are_dropped_with_one_notice(
    logs: pytest.LogCaptureFixture,
) -> None:
    relay = ClientLogRelay(max_events=2, window_s=60.0, clock=FakeClock())

    for _ in range(5):
        relay.record(message())

    assert len(records(logs, "bridge.client.player")) == 2
    assert len(records(logs, "bridge.client.log.throttled")) == 1


def test_rate_limit_resets_after_the_window(logs: pytest.LogCaptureFixture) -> None:
    clock = FakeClock()
    relay = ClientLogRelay(max_events=1, window_s=60.0, clock=clock)
    relay.record(message())
    relay.record(message())

    clock.now += 60.0
    relay.record(message())

    assert len(records(logs, "bridge.client.player")) == 2
    assert len(records(logs, "bridge.client.log.throttled")) == 1


def test_the_browser_ships_exactly_the_fields_the_bridge_keeps() -> None:
    """`SHIPPED_FIELDS` in web/core/diagnostics.js mirrors `ALLOWED_FIELDS`.

    A field on one list only is silently lost: the bridge kept `files` for a
    while that the browser never sent.
    """
    source = (Path(__file__).parents[3] / "web/core/diagnostics.js").read_text()
    block = re.search(r"SHIPPED_FIELDS = new Set\(\[(.*?)\]\)", source, re.DOTALL)
    assert block is not None
    assert set(re.findall(r'"(\w+)"', block.group(1))) == ALLOWED_FIELDS


def identified(**identity: str) -> ClientLogRelay:
    """A relay whose connection has said which client it is."""
    relay = ClientLogRelay()
    relay.identify(HelloPayload(v=PROTOCOL_VERSION, **identity))
    return relay


def test_an_event_carries_the_client_the_connection_announced(
    logs: pytest.LogCaptureFixture,
) -> None:
    """The query the 2026-11-29 session wanted: these bytes, from which client."""
    relay = identified(
        client="obsidian", client_version="0.0.20", host="obsidian/1.15.1", os="ios/26"
    )

    relay.record(message("mic.recording.stopped", ClientLogLevel.INFO, bytes=0))

    [record] = records(logs, "bridge.client.mic.recording.stopped")
    assert record.__dict__["client"] == "obsidian"
    assert record.__dict__["client_version"] == "0.0.20"
    assert record.__dict__["client_host"] == "obsidian/1.15.1"
    assert record.__dict__["client_os"] == "ios/26"
    assert record.__dict__["bytes"] == 0


def test_every_event_of_a_connection_is_stamped_not_only_the_first(
    logs: pytest.LogCaptureFixture,
) -> None:
    """The identity is sent once, so it has to outlive the frame that carried it."""
    relay = identified(client="web")

    relay.record(message("ui.main.tapped", ClientLogLevel.INFO))
    relay.record(message("app.turn.started", ClientLogLevel.INFO))

    assert [r.__dict__["client"] for r in records(logs, "bridge.client.")] == ["web", "web"]


def test_an_event_from_a_client_that_named_itself_in_part_omits_the_rest(
    logs: pytest.LogCaptureFixture,
) -> None:
    """The web page has no host app, and an absent fact is absent, not empty."""
    relay = identified(client="web", os="ios/26")

    relay.record(message("ui.main.tapped", ClientLogLevel.INFO))

    [record] = records(logs, "bridge.client.ui.main.tapped")
    assert record.__dict__["client"] == "web"
    assert "client_host" not in record.__dict__
    assert "client_version" not in record.__dict__


def test_an_event_from_a_connection_that_said_nothing_is_logged_unstamped(
    logs: pytest.LogCaptureFixture,
) -> None:
    """Every identity field is optional, so an unidentified client still logs."""
    relay = identified()

    relay.record(message("ui.main.tapped", ClientLogLevel.INFO))

    [record] = records(logs, "bridge.client.ui.main.tapped")
    assert not IDENTITY_FIELDS & record.__dict__.keys()


def test_an_event_cannot_overwrite_the_stamp_with_a_field_of_its_own(
    logs: pytest.LogCaptureFixture,
) -> None:
    """A client that claims to be another one must not be believed."""
    relay = identified(client="obsidian")

    relay.record(
        message("ui.main.tapped", ClientLogLevel.INFO, client="web", client_os="android/14")
    )

    [record] = records(logs, "bridge.client.ui.main.tapped")
    assert record.__dict__["client"] == "obsidian"
    assert "client_os" not in record.__dict__


def test_the_stamp_names_nothing_an_event_may_also_name() -> None:
    """Disjoint by construction, so a new allowlist entry cannot shadow a stamp.

    An event field named `client` is dropped by the allowlist before the stamp
    is applied, and the stamp is applied last. This test is the guard on the
    first half: adding `client` or `os` to `ALLOWED_FIELDS` must fail here.
    """
    assert not IDENTITY_FIELDS & ALLOWED_FIELDS


def test_the_browser_truncates_to_the_field_cap_the_protocol_allows() -> None:
    """`MAX_FIELDS` in web/core/diagnostics.js mirrors the protocol's cap.

    The browser truncates to its own number, so a cap larger there than here
    means the bridge refuses the frames that carry the most: v12 raised both
    from 8 to 12, because `mic.recording.stopped` already filled eight.
    """
    source = (Path(__file__).parents[3] / "web/core/diagnostics.js").read_text()
    found = re.search(r"MAX_FIELDS = (\d+)", source)
    assert found is not None
    assert int(found.group(1)) == MAX_CLIENT_LOG_FIELDS == 12
