"""Any OpenAI-compatible chat server as an agent backend.

Ollama, llama.cpp's server, vLLM, LM Studio, OpenRouter and OpenAI itself all
serve `POST /v1/chat/completions` with `stream: true`. That endpoint is
stateless, so **the bridge keeps the conversation**: each session's exchanges
live here, seeded from the turn history after a restart, and End session's new
session key starts a fresh one (docs/plans/completed/plan-open-source.md, slice 2).

- The brief prompt goes in as the **system message**, after a short persona
  naming the assistant, so a raw model answers as the bridge's name.
- No skills and no files: plain chat servers have neither.
- A model that thinks out loud in a leading `<think>…</think>` block has that
  block dropped before anything is shown or spoken.
- Only the reply text and error kinds leave this module; the API key never
  does, and it is a redaction literal everywhere else.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Final

import httpx

from onprem_jarvis.bridge.agent import (
    AgentCapabilities,
    AgentEvent,
    AgentRequest,
    ReplyFinal,
)
from onprem_jarvis.bridge.agent_openai_stream import refusal, reply_events
from onprem_jarvis.bridge.config_agents import OpenAISettings
from onprem_jarvis.bridge.exceptions import AgentError
from onprem_jarvis.core.exceptions import OperationTimeoutError
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import SkillInfo

logger = get_logger(__name__)

#: Connecting, and checking the server at startup and for readiness.
CONNECT_TIMEOUT_S: Final = 5.0
#: The longest gap between two streamed chunks, including the first: a large
#: model on a CPU can take this long to start answering.
READ_TIMEOUT_S: Final = 120.0
_STREAM_TIMEOUT: Final = httpx.Timeout(READ_TIMEOUT_S, connect=CONNECT_TIMEOUT_S)


#: One finished exchange: what the user said, and the reply.
Exchange = tuple[str, str]
#: A session's earlier exchanges, oldest first, e.g. from the turn history.
PastExchanges = Callable[[str], Sequence[Exchange]]


def _no_past(_session_key: str) -> Sequence[Exchange]:
    return ()


def _system_message(settings: OpenAISettings, name: str, brief: str) -> str:
    persona = settings.system_prompt.replace("{name}", name).strip()
    return "\n\n".join(part for part in (persona, brief.strip()) if part)


class OpenAIAgent:
    """An OpenAI-compatible chat server as an `AgentBackend`; text only.

    Args:
        http: Shared async HTTP client; the caller owns its lifecycle.
        settings: Where the server is and which model to ask.
        name: The bridge's name, for the persona.
        past: A session's earlier exchanges, read once per session key, so a
            restarted bridge carries on the conversation.
    """

    capabilities: Final = AgentCapabilities()

    def __init__(
        self,
        http: httpx.AsyncClient,
        settings: OpenAISettings,
        *,
        name: str,
        past: PastExchanges = _no_past,
    ) -> None:
        self._http = http
        self._settings = settings
        self._name = name
        self._past = past
        self._headers = {"Authorization": f"Bearer {settings.api_key}"} if settings.api_key else {}
        self._conversations: dict[str, list[Exchange]] = {}
        self._aborts: dict[str, asyncio.Event] = {}

    def _url(self, path: str) -> str:
        return f"{self._settings.base_url}{path}"

    async def start(self) -> None:
        """Check the server answers and serves the model.

        A server without `/models` is trusted, with a warning.

        Raises:
            AgentError: The server is unreachable, refused the key, or does not
                list the configured model.
        """
        try:
            response = await self._http.get(
                self._url("/models"), headers=self._headers, timeout=CONNECT_TIMEOUT_S
            )
        except httpx.HTTPError as error:
            raise AgentError(
                f"Cannot reach the OpenAI-compatible server at {self._settings.base_url} "
                f"({type(error).__name__}). Start it, or fix OPENAI_BASE_URL."
            ) from error
        if response.status_code in (401, 403):
            raise AgentError(
                f"The server at {self._settings.base_url} refused the API key "
                f"({response.status_code}). Check OPENAI_API_KEY."
            )
        if response.status_code != 200:
            logger.warning(
                "bridge.agent.openai.models.unlisted", extra=log_fields(status=response.status_code)
            )
            return
        served = self._served_models(response)
        if served and self._settings.model not in served:
            raise AgentError(
                f"The server at {self._settings.base_url} does not serve OPENAI_MODEL="
                f"{self._settings.model}. It serves: {', '.join(sorted(served))}. "
                "Pull the model (Ollama: `ollama pull <name>`) or change OPENAI_MODEL."
            )
        logger.info("bridge.agent.openai.ready", extra=log_fields(model=self._settings.model))

    @staticmethod
    def _served_models(response: httpx.Response) -> set[str]:
        try:
            data = response.json().get("data")
        except (ValueError, AttributeError):
            return set()
        if not isinstance(data, list):
            return set()
        return {
            entry["id"]
            for entry in data
            if isinstance(entry, dict) and isinstance(entry.get("id"), str)
        }

    async def close(self) -> None:
        """Nothing to close: the HTTP client belongs to the caller."""

    async def health(self) -> bool:
        """True when the server answers `/models` at all."""
        try:
            response = await self._http.get(
                self._url("/models"), headers=self._headers, timeout=CONNECT_TIMEOUT_S
            )
        except httpx.HTTPError:
            return False
        return response.status_code < 500

    async def list_skills(self) -> list[SkillInfo]:
        """No skills."""
        return []

    def conversation(self, session_key: str) -> list[Exchange]:
        """The session's exchanges so far, seeded once from `past`."""
        if session_key not in self._conversations:
            self._conversations[session_key] = list(self._past(session_key))
        return self._conversations[session_key]

    def messages(self, session_key: str, request: AgentRequest) -> list[dict[str, str]]:
        """The chat messages for one turn: system, recent exchanges, then the user's words."""
        messages = []
        if system := _system_message(self._settings, self._name, request.brief):
            messages.append({"role": "system", "content": system})
        keep = self._settings.history_turns
        for user, reply in self.conversation(session_key)[-keep:] if keep else []:
            messages += [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        messages.append({"role": "user", "content": request.text})
        return messages

    @traced
    async def send(self, session_key: str, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        """Stream one reply; remember the exchange once it is complete.

        Raises:
            AgentError: The server could not be reached or dropped the stream.
            OperationTimeoutError: No chunk arrived within `READ_TIMEOUT_S`.
        """
        aborted = self._aborts[session_key] = asyncio.Event()
        body = {"model": self._settings.model, "messages": self.messages(session_key, request)}
        try:
            async with self._http.stream(
                "POST",
                self._url("/chat/completions"),
                json={**body, "stream": True},
                headers=self._headers,
                timeout=_STREAM_TIMEOUT,
            ) as response:
                if response.status_code != 200:
                    yield await refusal(response)
                    return
                async for event in reply_events(response.aiter_lines(), aborted):
                    if isinstance(event, ReplyFinal):
                        self.conversation(session_key).append((request.text, event.text))
                    yield event
        except httpx.TimeoutException as error:
            raise OperationTimeoutError(
                f"The model {self._settings.model} sent nothing for {READ_TIMEOUT_S:.0f} s."
            ) from error
        except httpx.HTTPError as error:
            raise AgentError(
                f"The OpenAI-compatible server failed mid-reply ({type(error).__name__})."
            ) from error
        finally:
            if self._aborts.get(session_key) is aborted:
                del self._aborts[session_key]

    async def abort(self, session_key: str) -> None:
        """Stop the session's reply at once; the exchange is not remembered."""
        if (aborted := self._aborts.get(session_key)) is not None:
            aborted.set()
