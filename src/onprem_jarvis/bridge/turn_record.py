"""The latest turn's record, kept from the frames sent for it.

A turn runs on the bridge whether or not a page is connected, so a page that
comes back needs to know what it missed. The record is built from the same
redacted frames a watching page would have seen, so the two cannot disagree
(docs/plans/completed/plan-persistent-turns.md).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from onprem_jarvis.protocol import (
    AttachmentInfo,
    Error,
    Message,
    ReplyDelta,
    ReplyFinal,
    ReplySegment,
    Status,
    Transcript,
    TurnContextPayload,
    TurnPhase,
    TurnRecordPayload,
)

#: What each of a turn's attachment ids is called: `(id, name, bytes)`.
AttachmentNames = Callable[[str, Sequence[str]], Sequence[tuple[str, str, int]]]


class TurnRecorder:
    """Keeps the record of the latest turn, until a new one or End session.

    Args:
        names: What the turn's attachment ids are called
            (`AttachmentStore.named`). `None` records no names, which is what
            a bridge with no attachment store does.
    """

    def __init__(self, names: AttachmentNames | None = None) -> None:
        self._record: TurnRecordPayload | None = None
        self._session: str | None = None
        self._names = names

    @property
    def record(self) -> TurnRecordPayload | None:
        """The latest turn as it stands, or `None` before any turn."""
        return self._record

    @property
    def session(self) -> str | None:
        """The agent session the latest turn went to, for its history."""
        return self._session

    def begin(
        self,
        turn: str,
        *,
        session: str,
        phase: TurnPhase,
        label: str,
        context: TurnContextPayload,
        heard: str | None,
    ) -> None:
        """Start recording `turn`, in agent session `session`, replacing the last turn's record."""
        self._session = session
        self._record = TurnRecordPayload(
            turn=turn,
            phase=phase,
            label=label,
            context=context,
            heard=heard,
            attachments=self._attachments(session, context),
        )

    def _attachments(self, session: str, context: TurnContextPayload) -> list[AttachmentInfo]:
        """What the turn's uploads are called, for a page that was not there."""
        if self._names is None or not context.attachments:
            return []
        return [
            AttachmentInfo(id=one, name=name, bytes=size)
            for one, name, size in self._names(session, context.attachments)
        ]

    def apply(self, message: Message) -> None:
        """Fold one browser-bound frame into the record, if it is about this turn."""
        record = self._record
        if record is None or message.turn != record.turn:
            return
        update = _update_for(message, record)
        if update:
            self._record = record.model_copy(update=update)

    def clear(self) -> None:
        """Forget the latest turn: End session started a new conversation."""
        self._record = None
        self._session = None


def _update_for(message: Message, record: TurnRecordPayload) -> dict[str, Any]:
    if isinstance(message, Status):
        return {"phase": message.payload.phase, "label": message.payload.label}
    if isinstance(message, Transcript):
        return {"heard": message.payload.text}
    if isinstance(message, ReplyDelta):
        return {"reply": (record.reply or "") + message.payload.text}
    if isinstance(message, ReplyFinal):
        return {"reply": message.payload.text, "answered": True}
    if isinstance(message, ReplySegment):
        return {"spoken": max(record.spoken, message.payload.segment + 1)}
    if isinstance(message, Error):
        return {"error": message.payload}
    return {}
