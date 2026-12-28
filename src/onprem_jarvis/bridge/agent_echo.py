"""An agent that says back what it heard: the bridge with no agent to run.

For trying the page, the speech path and the protocol end to end, and for
tests. It streams the user's words a word at a time, ignores the brief prompt
and attachments, and declares no skills or files.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Final

from onprem_jarvis.bridge.agent import (
    AgentCapabilities,
    AgentEvent,
    AgentRequest,
    ReplyDelta,
    ReplyFinal,
    RunAborted,
)
from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.protocol import SkillInfo

logger = get_logger(__name__)

#: Pause between words, so streaming captions are visible.
WORD_DELAY_S: Final = 0.05


def echo_reply(text: str) -> str:
    """What the echo agent answers to `text`."""
    return f"You said: {text.strip()}"


class EchoAgent:
    """Replies `You said: <words>`, streamed word by word.

    Args:
        word_delay_s: Pause before each word after the first.
    """

    capabilities: Final = AgentCapabilities()

    def __init__(self, *, word_delay_s: float = WORD_DELAY_S) -> None:
        self._word_delay_s = word_delay_s
        self._aborted: set[str] = set()

    async def start(self) -> None:
        """Nothing to connect to."""
        logger.info("bridge.agent.echo.ready")

    async def close(self) -> None:
        """Nothing to close."""

    async def health(self) -> bool:
        """Always ready."""
        return True

    async def list_skills(self) -> list[SkillInfo]:
        """No skills."""
        return []

    async def send(self, session_key: str, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        """Stream the echo, then the whole reply; stop early if aborted."""
        self._aborted.discard(session_key)
        reply = echo_reply(request.text)
        words = reply.split(" ")
        for index, word in enumerate(words):
            if index:
                await asyncio.sleep(self._word_delay_s)
            if session_key in self._aborted:
                self._aborted.discard(session_key)
                yield RunAborted()
                return
            yield ReplyDelta(word if index == 0 else f" {word}")
        logger.info("bridge.agent.echo.replied", extra=log_fields(chars=len(reply)))
        yield ReplyFinal(reply)

    async def abort(self, session_key: str) -> None:
        """Stop the session's echo before its next word."""
        self._aborted.add(session_key)
