"""The echo agent: the bridge with no agent to run."""

from __future__ import annotations

import asyncio

from onprem_jarvis.bridge.agent import AgentEvent, AgentRequest, ReplyDelta, ReplyFinal, RunAborted
from onprem_jarvis.bridge.agent_echo import EchoAgent, echo_reply
from onprem_jarvis.bridge.skills import SkillCatalog


def run(agent: EchoAgent, text: str, *, abort_after: int | None = None) -> list[AgentEvent]:
    async def scenario() -> list[AgentEvent]:
        events: list[AgentEvent] = []
        async for event in agent.send("echo", AgentRequest(text=text, brief="Be brief.")):
            events.append(event)
            if len(events) == abort_after:
                await agent.abort("echo")
        return events

    return asyncio.run(scenario())


def test_echo_streams_the_words_back_then_the_whole_reply() -> None:
    events = run(EchoAgent(word_delay_s=0), " what time is it ")

    deltas = [event.text for event in events if isinstance(event, ReplyDelta)]
    assert "".join(deltas) == "You said: what time is it"
    assert len(deltas) == 6
    assert events[-1] == ReplyFinal("You said: what time is it")


def test_echo_ignores_the_brief_prompt() -> None:
    assert "Be brief" not in echo_reply("hi")
    assert "Be brief" not in run(EchoAgent(word_delay_s=0), "hi")[-1].text  # type: ignore[union-attr]


def test_echo_aborted_mid_reply_ends_with_run_aborted() -> None:
    events = run(EchoAgent(word_delay_s=0), "one two three four", abort_after=2)

    assert events[-1] == RunAborted()
    assert not any(isinstance(event, ReplyFinal) for event in events)


def test_an_abort_with_nothing_running_does_not_cut_the_next_reply() -> None:
    agent = EchoAgent(word_delay_s=0)
    asyncio.run(agent.abort("echo"))

    assert run(agent, "hello")[-1] == ReplyFinal("You said: hello")


def test_echo_is_always_healthy_and_needs_no_connection() -> None:
    agent = EchoAgent()

    async def scenario() -> bool:
        await agent.start()
        healthy = await agent.health()
        await agent.close()
        return healthy

    assert asyncio.run(scenario()) is True
    assert agent.capabilities.skills is False
    assert agent.capabilities.files is False


def test_echo_lists_no_skills() -> None:
    assert asyncio.run(SkillCatalog(EchoAgent()).refresh()) == []
