"""An OpenAI-compatible chat server as the agent: thinking, failures and abort."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest

from onprem_jarvis.bridge.agent import (
    AgentEvent,
    AgentRequest,
    ReplyDelta,
    ReplyFinal,
    RunAborted,
    RunFailed,
)
from onprem_jarvis.bridge.agent_openai_stream import MAX_ERROR_BYTES, ThinkFilter
from onprem_jarvis.bridge.exceptions import AgentError
from onprem_jarvis.core.exceptions import OperationTimeoutError

from .openai_rig import Server, agent_on, chat, run, sse

# Thinking


def test_a_leading_think_block_is_dropped_even_when_split_across_chunks() -> None:
    server = Server(chat("<th", "ink>Let me see", " ...</thi", "nk>\n\nIt is ", "noon."))

    events = run(agent_on(server))

    assert [e.text for e in events if isinstance(e, ReplyDelta)] == ["It is ", "noon."]
    assert events[-1] == ReplyFinal("It is noon.")


def test_the_remembered_reply_has_no_thinking_in_it() -> None:
    server = Server(chat("<think>hmm</think>Noon."), chat("ok"))
    agent = agent_on(server)

    run(agent, "time?")
    run(agent, "thanks")

    assert {"role": "assistant", "content": "Noon."} in server.body()["messages"]


@pytest.mark.parametrize(
    ("pieces", "shown"),
    [
        (["Hello", " world"], ["Hello", " world"]),
        (["<b>bold</b>"], ["<b>bold</b>"]),
        (["<"], ["<"]),
        (["  <think>only thinking"], []),
        (["<think>a</think>", "b"], ["b"]),
    ],
)
def test_think_filter(pieces: list[str], shown: list[str]) -> None:
    think = ThinkFilter()

    released = [think.push(piece) for piece in pieces] + [think.flush()]

    assert [text for text in released if text] == shown


# Failures


def test_a_refusal_fails_the_run_with_the_status_and_the_servers_message() -> None:
    server = Server(httpx.Response(404, json={"error": {"message": "model 'tiny' not found"}}))

    events = run(agent_on(server))

    assert events == [RunFailed(kind="http_404", message="model 'tiny' not found")]


def test_a_long_refusal_is_read_only_up_to_its_cap() -> None:
    server = Server(httpx.Response(500, content=b"x" * 10_000))

    [failed] = run(agent_on(server))

    assert isinstance(failed, RunFailed)
    assert failed.message == "x" * MAX_ERROR_BYTES


def test_a_reply_short_enough_to_look_like_thinking_still_arrives() -> None:
    assert run(agent_on(Server(chat("<"))))[-1] == ReplyFinal("<")


def test_a_refusal_with_a_plain_body_keeps_its_text() -> None:
    server = Server(httpx.Response(502, content=b"Bad Gateway"))

    assert run(agent_on(server)) == [RunFailed(kind="http_502", message="Bad Gateway")]


def test_an_error_inside_the_stream_fails_the_run() -> None:
    body = b'data: {"error": {"message": "out of memory"}}\n\n'
    server = Server(httpx.Response(200, content=body))

    assert run(agent_on(server)) == [RunFailed(kind="stream_error", message="out of memory")]


def test_an_empty_reply_fails_the_run() -> None:
    server = Server(chat("  "))

    assert run(agent_on(server)) == [
        RunFailed(kind="empty", message="The model sent no reply text.")
    ]


def test_an_unreachable_server_is_an_agent_error() -> None:
    server = Server(httpx.ConnectError("refused"))

    with pytest.raises(AgentError, match="failed mid-reply"):
        run(agent_on(server))


def test_a_silent_server_is_a_timeout() -> None:
    server = Server(httpx.ReadTimeout("slow"))

    with pytest.raises(OperationTimeoutError, match="tiny"):
        run(agent_on(server))


# Abort


class _Hanging(httpx.AsyncByteStream):
    """Says one chunk, then nothing until closed."""

    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield sse("Thinking about", finish=False, done=False)
        await asyncio.Event().wait()

    async def aclose(self) -> None:
        self.closed = True


def test_abort_ends_a_reply_waiting_on_the_server_at_once_and_forgets_it() -> None:
    stream = _Hanging()
    server = Server(httpx.Response(200, stream=stream), chat("ok"))
    agent = agent_on(server)

    async def scenario() -> list[AgentEvent]:
        events: list[AgentEvent] = []

        async def abort_while_waiting() -> None:
            await asyncio.sleep(0.05)  # the reply is now blocked on the server
            await agent.abort("openai")

        async for event in agent.send("openai", AgentRequest(text="long question")):
            events.append(event)
            if isinstance(event, ReplyDelta):
                aborting = asyncio.create_task(abort_while_waiting())
        await aborting
        return events

    events = asyncio.run(asyncio.wait_for(scenario(), timeout=2))
    run(agent, "next")

    assert events == [ReplyDelta("Thinking about"), RunAborted()]
    assert stream.closed
    assert [m["content"] for m in server.body()["messages"] if m["role"] != "system"] == ["next"]


def test_an_abort_with_nothing_running_does_not_cut_the_next_reply() -> None:
    agent = agent_on(Server(chat("fine")))
    asyncio.run(agent.abort("openai"))

    assert run(agent)[-1] == ReplyFinal("fine")


def test_an_abort_between_chunks_ends_the_reply_before_the_next_one() -> None:
    agent = agent_on(Server(chat("one", " two", " three")))

    async def scenario() -> list[AgentEvent]:
        events: list[AgentEvent] = []
        async for event in agent.send("openai", AgentRequest(text="count")):
            events.append(event)
            await agent.abort("openai")
        return events

    assert asyncio.run(scenario()) == [ReplyDelta("one"), RunAborted()]
