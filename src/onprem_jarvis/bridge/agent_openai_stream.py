"""Reading an OpenAI-compatible chat stream: server-sent events into agent events.

Split from `agent_openai`, which owns the conversation and the HTTP calls.
Each `data:` line is one JSON chunk whose `choices[0].delta.content` is the
next piece of the reply; `data: [DONE]` ends it. Blank lines, `:` comments and
`event:` lines carry nothing here.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any, Final

import httpx

from onprem_jarvis.bridge.agent import AgentEvent, ReplyDelta, ReplyFinal, RunAborted, RunFailed
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

_DATA: Final = "data:"
_DONE: Final = "[DONE]"
_THINK_OPEN: Final = "<think>"
_THINK_CLOSE: Final = "</think>"
#: How much of an error body to read for its message.
MAX_ERROR_BYTES: Final = 2048
#: `_next_line`'s answer when the stream ended.
_END: Final = "\0end"


class ThinkFilter:
    """Drops a leading `<think>…</think>` block from a streamed reply.

    Text is held back only while it could still be the start of that block.
    A reply with no such block passes through as soon as that is certain.
    """

    def __init__(self) -> None:
        self._held = ""
        self._state = "start"  # start, thinking, or open (passing through)

    def push(self, text: str) -> str:
        """Add streamed `text`; return what may be shown now."""
        if self._state == "open":
            return text
        self._held += text
        if self._state == "start":
            lead = self._held.lstrip()
            if _THINK_OPEN.startswith(lead):
                return ""  # still could be `<think>`
            if not lead.startswith(_THINK_OPEN):
                return self._open(self._held)
            self._state = "thinking"
            self._held = lead[len(_THINK_OPEN) :]
        end = self._held.find(_THINK_CLOSE)
        if end < 0:
            return ""
        return self._open(self._held[end + len(_THINK_CLOSE) :].lstrip())

    def flush(self) -> str:
        """At the end of the reply: what was held back that was not thinking."""
        held, self._held = self._held, ""
        return held if self._state == "start" and held.strip() else ""

    def _open(self, text: str) -> str:
        self._state = "open"
        self._held = ""
        return text


def chunk_text(chunk: Any) -> tuple[str, bool]:
    """The reply text in one streamed chunk, and whether it says the reply ended."""
    choices = chunk.get("choices") if isinstance(chunk, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return "", False
    delta = choices[0].get("delta")
    content = delta.get("content") if isinstance(delta, dict) else None
    return (content if isinstance(content, str) else ""), choices[0].get(
        "finish_reason"
    ) is not None


def error_message(body: bytes) -> str:
    """The server's own error message, from an OpenAI-style error body if it is one."""
    try:
        error = json.loads(body).get("error")
    except (ValueError, AttributeError):
        error = None
    message = error.get("message") if isinstance(error, dict) else error
    return message if isinstance(message, str) else body.decode("utf-8", "replace").strip()


async def refusal(response: httpx.Response) -> RunFailed:
    """A non-200 answer as a failed run, with the server's own message."""
    body = b""
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) >= MAX_ERROR_BYTES:
            break
    logger.warning("bridge.agent.openai.refused", extra=log_fields(status=response.status_code))
    return RunFailed(
        kind=f"http_{response.status_code}", message=error_message(body[:MAX_ERROR_BYTES])
    )


async def reply_events(
    lines: AsyncIterator[str], aborted: asyncio.Event
) -> AsyncIterator[AgentEvent]:
    """The reply's events from the stream's lines, ending in exactly one terminal event."""
    think = ThinkFilter()
    reply = ""
    finished = False
    async for chunk in _chunks(lines, aborted):
        if chunk is None:
            yield RunAborted()
            return
        if chunk.get("error") is not None:
            yield RunFailed(kind="stream_error", message=error_message(json.dumps(chunk).encode()))
            return
        text, ended = chunk_text(chunk)
        finished = finished or ended
        if released := think.push(text):
            reply += released
            yield ReplyDelta(released)
    if rest := think.flush():
        reply += rest
        yield ReplyDelta(rest)
    yield _ending(reply.strip(), finished=finished)


def _ending(reply: str, *, finished: bool) -> AgentEvent:
    if not reply:
        return RunFailed(kind="empty", message="The model sent no reply text.")
    if not finished:
        logger.warning("bridge.agent.openai.stream.unfinished")
    logger.info("bridge.agent.openai.replied", extra=log_fields(chars=len(reply)))
    return ReplyFinal(reply)


async def _chunks(
    lines: AsyncIterator[str], aborted: asyncio.Event
) -> AsyncIterator[dict[str, Any] | None]:
    """Each JSON chunk until `[DONE]` or the stream's end; None once `aborted` is set."""
    while True:
        line = await _next_line(lines, aborted)
        if line is None:
            yield None
            return
        if line is _END or line.removeprefix(_DATA).strip() == _DONE:
            return
        if not line.startswith(_DATA):
            continue
        try:
            chunk = json.loads(line.removeprefix(_DATA))
        except ValueError:
            logger.warning("bridge.agent.openai.chunk.unreadable")
            continue
        if isinstance(chunk, dict):
            yield chunk


async def _next_line(lines: AsyncIterator[str], aborted: asyncio.Event) -> str | None:
    """The stream's next line, `_END` when it ended, or None as soon as `aborted` is set."""
    if aborted.is_set():
        return None
    read = asyncio.ensure_future(anext(lines, _END))
    wait = asyncio.ensure_future(aborted.wait())
    try:
        await asyncio.wait({read, wait}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        wait.cancel()
        if not read.done():
            read.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await read
    return read.result() if not read.cancelled() else None
