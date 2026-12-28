"""Fakes for the OpenAI-compatible agent's tests: a chat server and its streams."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from onprem_jarvis.bridge.agent import AgentEvent, AgentRequest
from onprem_jarvis.bridge.agent_openai import Exchange, OpenAIAgent
from onprem_jarvis.bridge.config_agents import OpenAISettings

BASE = "http://llm.test/v1"
SETTINGS = OpenAISettings(base_url=BASE, model="tiny")


def sse(*pieces: str, finish: bool = True, done: bool = True) -> bytes:
    """A streamed chat completion saying `pieces`, as the server sends it."""
    chunks: list[dict[str, Any]] = [
        {"choices": [{"delta": {"content": piece}, "finish_reason": None}]} for piece in pieces
    ]
    if finish:
        chunks.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


class Server:
    """A fake chat server: records requests, answers each from a queue."""

    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def body(self, index: int = -1) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[index].content)
        return body


def agent_on(
    server: Callable[[httpx.Request], httpx.Response],
    settings: OpenAISettings = SETTINGS,
    *,
    past: Callable[[str], Sequence[Exchange]] | None = None,
) -> OpenAIAgent:
    http = httpx.AsyncClient(transport=httpx.MockTransport(server))
    if past is None:
        return OpenAIAgent(http, settings, name="Relay")
    return OpenAIAgent(http, settings, name="Relay", past=past)


def run(
    agent: OpenAIAgent, text: str = "hello", *, key: str = "openai", brief: str = ""
) -> list[AgentEvent]:
    async def scenario() -> list[AgentEvent]:
        return [event async for event in agent.send(key, AgentRequest(text=text, brief=brief))]

    return asyncio.run(scenario())


def chat(*pieces: str) -> httpx.Response:
    return httpx.Response(200, content=sse(*pieces))


def models(*names: str) -> httpx.Response:
    return httpx.Response(200, json={"object": "list", "data": [{"id": name} for name in names]})


def start(agent: OpenAIAgent) -> None:
    asyncio.run(agent.start())
