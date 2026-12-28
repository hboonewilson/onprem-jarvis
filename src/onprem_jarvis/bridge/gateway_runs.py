"""Per-run ordering and reply reconstruction for gateway events.

What the gateway actually does (OpenClaw 2026.9.4 source, see
`docs/design/design-bridge-gateway-protocol.md`), and why this module looks like it does:

- `chat` payload `seq` is the run's *agent-event* seq, shared with tool and
  lifecycle streams and coalesced by delta pacing. Forward jumps are normal.
- Deltas are sent drop-if-slow, but every delta carries the cumulative text in
  `message`, so text is rebuilt from that snapshot and a lost delta self-heals.
- A paced flush may arrive late with an older seq, and the terminal flush shares
  its seq with the `final`. So strictly-lower delta seqs are dropped, repeats
  are de-duplicated by content, and terminal frames are always accepted once.
"""

from __future__ import annotations

from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from onprem_jarvis.bridge.agent import (
    AgentEvent,
    ReplyDelta,
    ReplyFinal,
    RunAborted,
    RunFailed,
    ToolActivity,
)
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

_NO_ERROR_MESSAGE: Final = "The agent run failed without a message."
_LOST_REPLY: Final = "The reply was lost in a gap in gateway events and was not in history."


class _ChatPayload(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    seq: int
    state: str
    delta_text: str | None = Field(default=None, alias="deltaText")
    replace: bool = False
    message: Any = None
    error_message: str | None = Field(default=None, alias="errorMessage")
    error_kind: str | None = Field(default=None, alias="errorKind")


def message_text(message: Any) -> str | None:
    """Extract plain text from a gateway chat message, or None if it has none.

    Accepts `{"content": [{"type": "text", "text": ...}, ...]}`, `{"content": str}`
    and `{"text": str}`; non-text content blocks are skipped.
    """
    if not isinstance(message, dict):
        return None
    content = message.get("content", message.get("text"))
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    return "".join(
        block["text"]
        for block in content
        if isinstance(block, dict) and isinstance(block.get("text"), str)
    )


class RunStream:
    """Turns one run's raw `chat` and `agent` payloads into `AgentEvent`s.

    Args:
        run_id: The run this stream belongs to, for logging.
        sent: The message text this run was started with. History recovery
            only trusts a reply that follows it.
    """

    def __init__(self, run_id: str, *, sent: str) -> None:
        self.run_id = run_id
        self._sent = sent.strip()
        self.finished = False
        self._delivered = ""
        self._diverged = False
        self._chat_seq = -1
        self._agent_seq = -1

    def on_chat(self, raw: dict[str, Any]) -> list[AgentEvent]:
        """Handle a `chat` event payload for this run."""
        try:
            payload = _ChatPayload.model_validate(raw)
        except ValidationError as error:
            logger.warning(
                "bridge.gateway.chat.rejected",
                extra=log_fields(run_id=self.run_id, problem=error.errors()[0]["msg"]),
            )
            return []
        if self.finished:
            return []
        if payload.state == "delta":
            return self._on_delta(payload)
        if payload.state == "final":
            return self._finish(ReplyFinal(message_text(payload.message) or self._delivered))
        if payload.state == "aborted":
            return self._finish(RunAborted())
        if payload.state == "error":
            failure = RunFailed(
                payload.error_kind or "unknown", payload.error_message or _NO_ERROR_MESSAGE
            )
            return self._finish(failure)
        return []

    def on_agent(self, raw: dict[str, Any]) -> list[AgentEvent]:
        """Handle an `agent` event payload; only tool lifecycle steps are kept."""
        seq, data = raw.get("seq"), raw.get("data")
        if self.finished or raw.get("stream") != "tool" or not isinstance(seq, int):
            return []
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            return []
        if seq <= self._agent_seq:
            return []
        self._agent_seq = seq
        return [ToolActivity(tool=data["name"], phase=str(data.get("phase", "unknown")))]

    def on_history(self, history: dict[str, Any]) -> list[AgentEvent]:
        """Reconcile after events may have been lost, from a `chat.history` result.

        If the run is no longer in flight its terminal frame was missed. Its
        reply is the last assistant message after *this run's* user message.
        Failing that, the text streamed so far; failing that, the run failed.
        Never just the latest assistant message: that may be the previous
        turn's reply (review finding #10).
        """
        if self.finished or history.get("inFlightRun"):
            return []
        recovered = self._reply_after_sent(history.get("messages"))
        logger.warning(
            "bridge.gateway.run.recovered_from_history",
            extra=log_fields(run_id=self.run_id, found=recovered is not None),
        )
        if recovered or self._delivered:
            return self._finish(ReplyFinal(recovered or self._delivered))
        return self._finish(RunFailed("unknown", _LOST_REPLY))

    def _reply_after_sent(self, messages: Any) -> str | None:
        rows = [m for m in messages if isinstance(m, dict)] if isinstance(messages, list) else []
        users = [i for i, m in enumerate(rows) if m.get("role") == "user"]
        if not users or not self._sent or self._sent not in (message_text(rows[users[-1]]) or ""):
            return None
        replies = [message_text(m) for m in rows[users[-1] + 1 :] if m.get("role") == "assistant"]
        return next((text for text in reversed(replies) if text), None)

    def _on_delta(self, payload: _ChatPayload) -> list[AgentEvent]:
        if payload.seq < self._chat_seq or self._diverged:
            return []
        self._chat_seq = payload.seq
        snapshot = message_text(payload.message)
        if snapshot is None:
            delta = payload.delta_text or ""
            snapshot = delta if payload.replace else self._delivered + delta
        if not snapshot.startswith(self._delivered):
            self._diverged = True
            logger.warning("bridge.gateway.reply.diverged", extra=log_fields(run_id=self.run_id))
            return []
        new_text = snapshot[len(self._delivered) :]
        self._delivered = snapshot
        return [ReplyDelta(new_text)] if new_text else []

    def _finish(self, event: AgentEvent) -> list[AgentEvent]:
        self.finished = True
        return [event]
