"""OpenClaw behind the agent seam: the same gateway traffic as before."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from onprem_jarvis.bridge.agent import AgentEvent, AgentRequest, ReplyFinal
from onprem_jarvis.bridge.agent_openclaw import (
    OpenClawAgent,
    openclaw_message,
    prefix_brief,
    usable_skills,
)
from onprem_jarvis.protocol import SkillInfo

from .fake_gateway import FakeGatewayTransport, chat_message
from .fake_turn_deps import skill
from .gateway_rig import SESSION, make_client, reply_with


def test_openclaw_message_is_brief_then_skills_then_files_then_words() -> None:
    request = AgentRequest(
        text="compare", brief="Be brief.", skills=("weather", "github"), files=("/a.md", "/n/")
    )

    assert openclaw_message(request) == (
        "Be brief.\n\n$weather $github\n\nFiles and folders for this turn:\n"
        "- /a.md\n- /n/\n\ncompare"
    )


def test_openclaw_message_with_only_words_is_the_words() -> None:
    assert openclaw_message(AgentRequest(text="hi")) == "hi"


def test_openclaw_agent_sends_the_composed_message_and_relays_the_run() -> None:
    gateway = FakeGatewayTransport()
    reply_with(gateway, ("chat", {"seq": 1, "state": "final", "message": chat_message("hello")}))
    agent = OpenClawAgent(make_client(gateway))

    async def scenario() -> tuple[bool, list[AgentEvent]]:
        await agent.start()
        healthy = await agent.health()
        stream = agent.send(SESSION, AgentRequest(text="hi", brief="Be brief."))
        events = [event async for event in stream]
        await agent.abort(SESSION)
        await agent.close()
        return healthy, events

    healthy, events = asyncio.run(scenario())

    assert healthy
    assert gateway.params("chat.send")["message"] == "Be brief.\n\nhi"
    assert gateway.params("chat.abort")["sessionKey"] == SESSION
    assert events == [ReplyFinal("hello")]
    assert gateway.closed


def test_openclaw_agent_lists_usable_skills_by_name_and_description_only() -> None:
    gateway = FakeGatewayTransport()
    status = {"skills": [skill("weather"), skill("github", disabled=True)], "workspaceDir": "/s"}
    gateway.handlers["skills.status"] = lambda _: (True, status)
    agent = OpenClawAgent(make_client(gateway))

    assert asyncio.run(agent.list_skills()) == [
        SkillInfo(name="weather", description="About weather.")
    ]
    assert agent.capabilities.skills and agent.capabilities.files


def test_prefix_brief_with_prompt_prefixes_the_user_text() -> None:
    assert prefix_brief("Keep it short.", "what is the build status") == (
        "Keep it short.\n\nwhat is the build status"
    )


def test_prefix_brief_blank_prompt_returns_text_unchanged() -> None:
    assert prefix_brief("   ", "hello") == "hello"


def test_prefix_brief_empty_prompt_returns_text_unchanged() -> None:
    assert prefix_brief("", "hello") == "hello"


def test_prefix_brief_prompt_whitespace_is_trimmed_before_prefixing() -> None:
    assert prefix_brief("  Be brief.\n ", "hi") == "Be brief.\n\nhi"


def test_agent_request_with_blank_words_is_refused() -> None:
    with pytest.raises(ValueError, match="no user text"):
        AgentRequest(text="  ", brief="Be brief.")


def test_usable_skills_are_the_eligible_enabled_user_invocable_ones_by_name() -> None:
    status = {
        "skills": [
            skill("weather"),
            skill("apple-notes", eligible=False),
            skill("github", disabled=True),
            skill("internal", userInvocable=False),
            skill("hidden", blockedByAllowlist=True),
            skill("filtered", blockedByAgentFilter=True),
            skill("gh-issues"),
        ]
    }

    assert usable_skills(status) == [
        SkillInfo(name="gh-issues", description="About gh-issues."),
        SkillInfo(name="weather", description="About weather."),
    ]


@pytest.mark.parametrize("name", ["two words", "BIG", "dots.in.name", "", 3])
def test_names_a_dollar_reference_could_not_match_are_left_out(name: object) -> None:
    assert usable_skills({"skills": [{**skill("x"), "name": name}]}) == []


@pytest.mark.parametrize("status", [{}, {"skills": "nope"}, {"skills": [1, None]}])
def test_an_unexpected_status_shape_lists_nothing(status: Mapping[str, Any]) -> None:
    assert usable_skills(status) == []


def test_a_missing_description_is_blank_and_duplicates_are_listed_once() -> None:
    status = {"skills": [skill("tmux", description=None), skill("tmux")]}

    assert usable_skills(status) == [SkillInfo(name="tmux", description="")]
