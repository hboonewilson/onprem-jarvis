"""An OpenAI-compatible chat server as the agent: streaming, the conversation, startup."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from onprem_jarvis.bridge.agent import (
    AgentCapabilities,
    ReplyDelta,
    ReplyFinal,
)
from onprem_jarvis.bridge.agent_openai import Exchange
from onprem_jarvis.bridge.config_agents import OpenAISettings
from onprem_jarvis.bridge.exceptions import AgentError

from .openai_rig import BASE, Server, agent_on, chat, models, run, sse, start

# Streaming


def test_a_reply_streams_as_deltas_then_the_whole_text() -> None:
    server = Server(chat("It is ", "three o'clock."))

    events = run(agent_on(server))

    assert events == [
        ReplyDelta("It is "),
        ReplyDelta("three o'clock."),
        ReplyFinal("It is three o'clock."),
    ]


def test_the_request_names_the_model_streams_and_posts_to_chat_completions() -> None:
    server = Server(chat("ok"))

    run(agent_on(server), "what time is it")

    assert str(server.requests[0].url) == f"{BASE}/chat/completions"
    body = server.body()
    assert body["model"] == "tiny"
    assert body["stream"] is True
    assert body["messages"][-1] == {"role": "user", "content": "what time is it"}


def test_the_system_message_is_the_persona_then_the_brief_prompt() -> None:
    server = Server(chat("ok"))

    run(agent_on(server), brief="Answer in one sentence.")

    assert server.body()["messages"][0] == {
        "role": "system",
        "content": "You are Relay, a helpful assistant the user talks to by voice."
        "\n\nAnswer in one sentence.",
    }


def test_no_persona_and_no_brief_sends_no_system_message() -> None:
    server = Server(chat("ok"))
    settings = OpenAISettings(base_url=BASE, model="tiny", system_prompt="")

    run(agent_on(server, settings))

    assert [m["role"] for m in server.body()["messages"]] == ["user"]


def test_an_api_key_is_sent_as_a_bearer_token_and_none_without_one() -> None:
    keyed, open_ = Server(chat("ok")), Server(chat("ok"))

    run(agent_on(keyed, OpenAISettings(base_url=BASE, model="tiny", api_key="sk-test")))
    run(agent_on(open_))

    assert keyed.requests[0].headers["Authorization"] == "Bearer sk-test"
    assert "Authorization" not in open_.requests[0].headers


def test_comments_blank_lines_and_unreadable_chunks_are_skipped() -> None:
    body = (
        b": keep-alive\n\nevent: message\ndata: {not json\n\ndata: 5\n\n"
        b'data: {"choices": [], "usage": {"total_tokens": 9}}\n\n' + sse("fine")
    )
    server = Server(httpx.Response(200, content=body))

    assert run(agent_on(server))[-1] == ReplyFinal("fine")


def test_a_stream_that_ends_without_done_still_delivers_its_reply() -> None:
    server = Server(httpx.Response(200, content=sse("cut", " short", finish=False, done=False)))

    assert run(agent_on(server))[-1] == ReplyFinal("cut short")


# The conversation


def test_the_next_turn_carries_the_earlier_exchange() -> None:
    server = Server(chat("Hi there."), chat("You said hello."))
    agent = agent_on(server)

    run(agent, "hello")
    run(agent, "what did I say")

    assert server.body()["messages"][-3:] == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "Hi there."},
        {"role": "user", "content": "what did I say"},
    ]


def test_only_the_most_recent_exchanges_are_sent() -> None:
    server = Server(chat("one"), chat("two"), chat("three"))
    agent = agent_on(
        server, OpenAISettings(base_url=BASE, model="tiny", system_prompt="", history_turns=1)
    )

    run(agent, "first")
    run(agent, "second")
    run(agent, "third")

    assert [m["content"] for m in server.body()["messages"]] == ["second", "two", "third"]


def test_zero_history_turns_sends_only_this_turn() -> None:
    server = Server(chat("one"), chat("two"))
    agent = agent_on(
        server, OpenAISettings(base_url=BASE, model="tiny", system_prompt="", history_turns=0)
    )

    run(agent, "first")
    run(agent, "second")

    assert server.body()["messages"] == [{"role": "user", "content": "second"}]


def test_a_new_session_key_starts_a_fresh_conversation() -> None:
    server = Server(chat("one"), chat("two"))
    agent = agent_on(server)

    run(agent, "first", key="openai")
    run(agent, "second", key="openai-20261021-120000")

    assert [m["role"] for m in server.body()["messages"]] == ["system", "user"]


def test_a_restarted_bridge_carries_on_from_the_history_read_once_per_session() -> None:
    reads: list[str] = []

    def past(key: str) -> list[Exchange]:
        reads.append(key)
        return [("my name is Sam", "Nice to meet you, Sam.")]

    server = Server(chat("Sam."), chat("Yes."))
    agent = agent_on(server, past=past)

    run(agent, "what is my name")
    run(agent, "sure?")

    assert reads == ["openai"]
    contents = [m["content"] for m in server.body()["messages"][1:]]
    assert contents == [
        "my name is Sam",
        "Nice to meet you, Sam.",
        "what is my name",
        "Sam.",
        "sure?",
    ]


def test_a_failed_reply_is_not_remembered() -> None:
    server = Server(httpx.Response(500, json={"error": {"message": "boom"}}), chat("ok"))
    agent = agent_on(server)

    run(agent, "first")
    run(agent, "second")

    assert [m["content"] for m in server.body()["messages"] if m["role"] != "system"] == ["second"]


# Startup and health


def test_start_accepts_a_server_that_serves_the_model() -> None:
    server = Server(models("tiny", "big"))

    start(agent_on(server))

    assert str(server.requests[0].url) == f"{BASE}/models"


def test_start_refuses_a_model_the_server_does_not_serve_naming_what_it_does() -> None:
    with pytest.raises(AgentError, match=r"OPENAI_MODEL=tiny.*big, huge"):
        start(agent_on(Server(models("huge", "big"))))


def test_start_refuses_an_unreachable_server_naming_the_setting() -> None:
    with pytest.raises(AgentError, match="OPENAI_BASE_URL"):
        start(agent_on(Server(httpx.ConnectError("refused"))))


def test_start_refuses_a_rejected_key_naming_the_setting() -> None:
    with pytest.raises(AgentError, match="OPENAI_API_KEY"):
        start(agent_on(Server(httpx.Response(401))))


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(404),
        httpx.Response(200, json={"data": "?"}),
        httpx.Response(200, content=b"<html>"),
    ],
)
def test_start_trusts_a_server_that_cannot_list_its_models(answer: httpx.Response) -> None:
    start(agent_on(Server(answer)))


@pytest.mark.parametrize(
    ("answer", "healthy"),
    [
        (models("tiny"), True),
        (httpx.Response(404), True),
        (httpx.Response(503), False),
        (httpx.ConnectError("x"), False),
    ],
)
def test_health_is_whether_the_server_answers(
    answer: httpx.Response | Exception, healthy: bool
) -> None:
    agent = agent_on(Server(answer))

    assert asyncio.run(agent.health()) is healthy


def test_a_chat_server_offers_no_skills_or_files() -> None:
    agent = agent_on(Server())

    assert agent.capabilities == AgentCapabilities()
    assert asyncio.run(agent.list_skills()) == []
    asyncio.run(agent.close())
