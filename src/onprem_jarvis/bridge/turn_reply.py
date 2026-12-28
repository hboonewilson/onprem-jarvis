"""Relays one agent run to the browser: redacted deltas, then the final text.

Split from `turn` so the state machine stays a sequencer; this is the part
that knows what each gateway event means for the browser.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable

from onprem_jarvis.bridge.agent import (
    AgentEvent,
    ReplyDelta,
    ReplyFinal,
    RunAborted,
    RunFailed,
    ToolActivity,
)
from onprem_jarvis.bridge.redaction import Redactor, StreamRedactor
from onprem_jarvis.bridge.turn_ports import ReplyChannel, TurnError
from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.protocol import ErrorCode, ReplyDeltaPayload, ReplyFinalPayload
from onprem_jarvis.protocol import ReplyDelta as ReplyDeltaMessage
from onprem_jarvis.protocol import ReplyFinal as ReplyFinalMessage

logger = get_logger(__name__)


async def relay_reply(
    events: AsyncIterator[AgentEvent],
    *,
    turn: str,
    channel: ReplyChannel,
    redactor: Redactor,
    on_tools: Callable[[], Awaitable[None]],
    mark: Callable[[str], None],
) -> str:
    """Stream a run's reply to `channel` and return its redacted final text.

    Args:
        events: The run's gateway events.
        turn: The turn the frames belong to.
        channel: Where browser-bound frames go.
        redactor: The gate applied to the streamed and the final text.
        on_tools: Called once, when the agent first uses a tool.
        mark: Records the `first_delta` and `reply_final` boundaries.

    Raises:
        TurnError: `agent_aborted`, or `agent_failed` when the run failed or
            ended without a reply.
    """
    used_tools = False
    stream = StreamRedactor(redactor)
    async for event in events:
        if isinstance(event, ReplyDelta):
            mark("first_delta")
            if released := stream.push(event.text):
                await channel.send(
                    ReplyDeltaMessage(turn=turn, payload=ReplyDeltaPayload(text=released))
                )
        elif isinstance(event, ToolActivity) and not used_tools:
            used_tools = True
            await on_tools()
        elif isinstance(event, ReplyFinal):
            mark("reply_final")
            await channel.send(
                ReplyFinalMessage(turn=turn, payload=ReplyFinalPayload(text=event.text))
            )
            return redactor.redact(event.text)
        elif isinstance(event, RunAborted):
            raise TurnError(ErrorCode.AGENT_ABORTED, "The agent run was aborted.", retryable=True)
        elif isinstance(event, RunFailed):
            logger.warning("bridge.turn.agent.failed", extra=log_fields(turn=turn, kind=event.kind))
            raise TurnError(
                ErrorCode.AGENT_FAILED,
                f"The agent failed ({event.kind}). Try again.",
                retryable=True,
            )
    raise TurnError(ErrorCode.AGENT_FAILED, "The agent run ended without a reply.", retryable=True)
