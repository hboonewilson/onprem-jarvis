"""What a turn tells the page about its progress: status labels and errors.

Split from `turn` so the state machine stays a sequencer, as `turn_reply` and
`turn_speech` are for the reply's text and audio.
"""

from __future__ import annotations

from typing import Final

from onprem_jarvis.bridge.turn_ports import TurnError
from onprem_jarvis.protocol import Error, ErrorPayload, Status, StatusPayload, TurnPhase

PHASE_LABELS: Final = {
    TurnPhase.IDLE: "Ready",
    TurnPhase.RECEIVING_AUDIO: "Listening…",
    TurnPhase.TRANSCRIBING: "Transcribing…",
    TurnPhase.AGENT_RUNNING: "Thinking…",
    TurnPhase.SYNTHESIZING: "Preparing speech…",
}
TOOLS_LABEL: Final = "Using tools…"


def status_message(turn: str, phase: TurnPhase, label: str | None = None) -> Status:
    """The `status` frame for `phase`, with its usual label unless given one."""
    return Status(turn=turn, payload=StatusPayload(phase=phase, label=label or PHASE_LABELS[phase]))


def error_message(turn: str | None, error: TurnError) -> Error:
    """The `error` frame that ends a turn with `error`."""
    payload = ErrorPayload(code=error.code, message=str(error), retryable=error.retryable)
    return Error(turn=turn, payload=payload)
