"""Tests for per-run ordering and text reconstruction of gateway events."""

from __future__ import annotations

from typing import Any

import pytest

from onprem_jarvis.bridge.agent import (
    ReplyDelta,
    ReplyFinal,
    RunAborted,
    RunFailed,
    ToolActivity,
    is_terminal,
)
from onprem_jarvis.bridge.gateway_runs import RunStream, message_text

RUN = "run-1"


def chat(seq: int, state: str = "delta", **fields: Any) -> dict[str, Any]:
    return {"runId": RUN, "sessionKey": "s", "seq": seq, "state": state, **fields}


def delta(seq: int, full: str, delta_text: str, **fields: Any) -> dict[str, Any]:
    message = {"role": "assistant", "content": [{"type": "text", "text": full}]}
    return chat(seq, deltaText=delta_text, message=message, **fields)


def tool(seq: int, phase: str, **data: Any) -> dict[str, Any]:
    return {"runId": RUN, "seq": seq, "stream": "tool", "ts": 1, "data": {"phase": phase, **data}}


def test_on_chat_deltas_yield_incremental_text() -> None:
    run = RunStream(RUN, sent="q")

    first = run.on_chat(delta(1, "Hel", "Hel"))
    second = run.on_chat(delta(3, "Hello", "lo"))

    assert first + second == [ReplyDelta("Hel"), ReplyDelta("lo")]


def test_on_chat_forward_seq_jump_is_normal_not_loss() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(1, "A", "A"))

    assert run.on_chat(delta(40, "AB", "B")) == [ReplyDelta("B")]


def test_on_chat_dropped_delta_heals_from_cumulative_snapshot() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(1, "One", "One"))

    # The delta carrying " two" was dropped by the gateway under backpressure.
    assert run.on_chat(delta(5, "One two three", " three")) == [ReplyDelta(" two three")]


def test_on_chat_lower_seq_delta_is_ignored() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(5, "Hello", "Hello"))

    assert run.on_chat(delta(4, "Hel", "Hel")) == []


def test_on_chat_repeated_delta_yields_nothing() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(5, "Hello", "Hello"))

    assert run.on_chat(delta(5, "Hello", "Hello")) == []


def test_on_chat_delta_without_snapshot_appends_delta_text() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(chat(1, deltaText="Hi"))

    assert run.on_chat(chat(2, deltaText=" there")) == [ReplyDelta(" there")]


def test_on_chat_replaced_text_stops_deltas_and_final_is_authoritative(
    logs: pytest.LogCaptureFixture,
) -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(1, "Draft", "Draft"))

    replaced = run.on_chat(delta(2, "Rewritten", "Rewritten", replace=True))
    later = run.on_chat(delta(3, "Rewritten more", " more"))
    final = run.on_chat(chat(3, "final", message={"content": [{"type": "text", "text": "Final"}]}))

    assert replaced == later == []
    assert final == [ReplyFinal("Final")]
    assert "bridge.gateway.reply.diverged" in logs.messages


def test_on_chat_final_with_same_seq_as_last_delta_is_accepted() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(9, "Done.", "Done."))

    final = run.on_chat(chat(9, "final", message={"content": [{"type": "text", "text": "Done."}]}))

    assert final == [ReplyFinal("Done.")]
    assert run.finished


def test_on_chat_final_without_message_uses_streamed_text() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(1, "Streamed", "Streamed"))

    assert run.on_chat(chat(2, "final")) == [ReplyFinal("Streamed")]


def test_on_chat_aborted_and_error_are_terminal() -> None:
    aborted = RunStream(RUN, sent="q").on_chat(chat(1, "aborted"))
    failed = RunStream(RUN, sent="q").on_chat(
        chat(1, "error", errorKind="timeout", errorMessage="model timed out")
    )

    assert aborted == [RunAborted()]
    assert failed == [RunFailed(kind="timeout", message="model timed out")]


def test_on_chat_error_without_fields_uses_defaults() -> None:
    assert RunStream(RUN, sent="q").on_chat(chat(1, "error")) == [
        RunFailed(kind="unknown", message="The agent run failed without a message.")
    ]


def test_on_chat_after_terminal_is_ignored() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(chat(1, "final"))

    assert run.on_chat(chat(2, "final")) == []
    assert run.on_chat(delta(3, "late", "late")) == []


@pytest.mark.parametrize("state", ["status", "something-new"])
def test_on_chat_non_text_states_yield_nothing(state: str) -> None:
    assert RunStream(RUN, sent="q").on_chat(chat(1, state, phase="thinking")) == []


def test_on_chat_malformed_payload_is_ignored(logs: pytest.LogCaptureFixture) -> None:
    assert RunStream(RUN, sent="q").on_chat({"runId": RUN, "seq": "x"}) == []
    assert "bridge.gateway.chat.rejected" in logs.messages


def test_on_agent_tool_event_yields_name_and_phase_only() -> None:
    run = RunStream(RUN, sent="q")

    events = run.on_agent(
        tool(4, "start", name="exec", toolCallId="t1", args={"cmd": "export TOKEN=sk-secret"})
    )

    assert events == [ToolActivity(tool="exec", phase="start")]
    assert "sk-secret" not in repr(events)


def test_on_agent_repeated_or_lower_seq_is_ignored() -> None:
    run = RunStream(RUN, sent="q")
    run.on_agent(tool(4, "start", name="exec"))

    assert run.on_agent(tool(4, "start", name="exec")) == []
    assert run.on_agent(tool(3, "update", name="exec")) == []


def test_on_agent_tool_seq_is_independent_of_chat_seq() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(10, "Hi", "Hi"))

    assert run.on_agent(tool(10, "result", name="read")) == [ToolActivity("read", "result")]


@pytest.mark.parametrize(
    "payload",
    [
        {"runId": RUN, "seq": 1, "stream": "assistant", "data": {"text": "x"}},
        {"runId": RUN, "seq": 1, "stream": "tool", "data": {"phase": "start"}},
        {"runId": RUN, "stream": "tool"},
    ],
)
def test_on_agent_non_tool_or_incomplete_events_yield_nothing(payload: dict[str, Any]) -> None:
    assert RunStream(RUN, sent="q").on_agent(payload) == []


def _user(text: str) -> dict[str, Any]:
    return {"role": "user", "content": text}


def _assistant(text: str) -> dict[str, Any]:
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


def test_on_history_finished_run_recovers_final_text() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(1, "Part", "Part"))
    history = {"messages": [_user("q"), _assistant("Partial answer, done.")]}

    assert run.on_history(history) == [ReplyFinal("Partial answer, done.")]
    assert run.finished


def test_on_history_matches_our_message_inside_a_gateway_envelope() -> None:
    run = RunStream(RUN, sent="what time is it")
    history = {"messages": [_user("[voice brief]\n\nwhat time is it"), _assistant("Noon.")]}

    assert run.on_history(history) == [ReplyFinal("Noon.")]


def test_on_history_never_returns_the_previous_turns_reply() -> None:
    """Review finding #10: our reply is not in history yet; the last one is old."""
    run = RunStream(RUN, sent="and tomorrow?")
    run.on_chat(delta(1, "Tomorrow", "Tomorrow"))
    history = {
        "messages": [_user("weather today?"), _assistant("Sunny today."), _user("and tomorrow?")]
    }

    assert run.on_history(history) == [ReplyFinal("Tomorrow")]


def test_on_history_whose_last_user_message_is_not_ours_is_not_trusted() -> None:
    run = RunStream(RUN, sent="and tomorrow?")
    run.on_chat(delta(1, "Tomorrow", "Tomorrow"))
    history = {"messages": [_user("weather today?"), _assistant("Sunny today.")]}

    assert run.on_history(history) == [ReplyFinal("Tomorrow")]


def test_on_history_with_nothing_recovered_or_streamed_fails_the_run() -> None:
    run = RunStream(RUN, sent="and tomorrow?")
    history = {"messages": [_user("weather today?"), _assistant("Sunny today.")]}

    [event] = run.on_history(history)

    assert isinstance(event, RunFailed)
    assert run.finished


def test_on_history_run_still_in_flight_yields_nothing() -> None:
    run = RunStream(RUN, sent="q")

    assert run.on_history({"messages": [], "inFlightRun": {"runId": RUN}}) == []
    assert not run.finished


def test_on_history_without_assistant_message_falls_back_to_streamed_text() -> None:
    run = RunStream(RUN, sent="q")
    run.on_chat(delta(1, "Streamed", "Streamed"))

    assert run.on_history({"messages": "garbage"}) == [ReplyFinal("Streamed")]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ({"content": [{"type": "text", "text": "a"}, {"type": "image"}, {"text": "b"}]}, "ab"),
        ({"content": "plain"}, "plain"),
        ({"text": "direct"}, "direct"),
        ({"content": 5}, None),
        ("nope", None),
        (None, None),
    ],
)
def test_message_text_extracts_text_tolerantly(message: Any, expected: str | None) -> None:
    assert message_text(message) == expected


def test_is_terminal_classifies_events() -> None:
    assert is_terminal(ReplyFinal("x"))
    assert is_terminal(RunAborted())
    assert is_terminal(RunFailed("k", "m"))
    assert not is_terminal(ReplyDelta("x"))
    assert not is_terminal(ToolActivity("t", "start"))
