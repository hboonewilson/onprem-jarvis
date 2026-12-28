"""The Skills tab: the agent's skills, listed and checked against each turn."""

from __future__ import annotations

import asyncio

from onprem_jarvis.bridge.exceptions import GatewayConnectionError
from onprem_jarvis.bridge.skills import SkillCatalog, answer_skills_list
from onprem_jarvis.protocol import Error, SkillInfo, Skills

from .fake_turn_deps import FakeSkillSource as FakeSource
from .fake_turn_deps import RecordingChannel


def test_refresh_lists_the_sources_skills() -> None:
    catalog = SkillCatalog(FakeSource("weather"))

    skills = asyncio.run(catalog.refresh())

    assert skills == [SkillInfo(name="weather", description="About weather.")]


def test_resolve_keeps_known_skills_in_order_once_each() -> None:
    source = FakeSource("weather", "github")
    catalog = SkillCatalog(source)

    async def scenario() -> list[str]:
        await catalog.refresh()
        return await catalog.resolve(["github", "nope", "weather", "github"])

    assert asyncio.run(scenario()) == ["github", "weather"]
    assert source.calls == 1, "resolving uses the listed skills, not a new call"


def test_resolve_before_any_listing_fetches_the_skills_once() -> None:
    source = FakeSource("weather")
    catalog = SkillCatalog(source)

    assert asyncio.run(catalog.resolve(["weather"])) == ["weather"]
    assert source.calls == 1


def test_resolve_nothing_asks_nothing() -> None:
    source = FakeSource()

    assert asyncio.run(SkillCatalog(source).resolve([])) == []
    assert source.calls == 0


def test_resolve_when_the_gateway_is_down_drops_the_skills_not_the_turn() -> None:
    source = FakeSource("weather")
    source.error = GatewayConnectionError("down")

    assert asyncio.run(SkillCatalog(source).resolve(["weather"])) == []


def test_answer_skills_list_sends_the_skills() -> None:
    channel = RecordingChannel()

    asyncio.run(answer_skills_list(SkillCatalog(FakeSource("weather")), channel))

    [message] = channel.messages
    assert isinstance(message, Skills)
    assert message.payload.skills == [SkillInfo(name="weather", description="About weather.")]


def test_answer_skills_list_when_the_gateway_fails_says_so_retryably() -> None:
    source = FakeSource()
    source.error = GatewayConnectionError("down")
    channel = RecordingChannel()

    asyncio.run(answer_skills_list(SkillCatalog(source), channel))

    [message] = channel.messages
    assert isinstance(message, Error)
    assert (message.payload.code, message.payload.retryable) == ("skills_unavailable", True)
