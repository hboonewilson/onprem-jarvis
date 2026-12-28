"""One turn's progress: the phase every page is told, and the turn's timeline.

Both the controller (receiving audio, idle) and the steps (transcribing,
thinking, speaking) move a turn through its phases, so each turn carries one
of these instead of the steps calling back into the controller.
"""

from __future__ import annotations

from onprem_jarvis.bridge.timeline import TurnTimeline
from onprem_jarvis.bridge.turn_ports import ReplyChannel
from onprem_jarvis.bridge.turn_status import status_message
from onprem_jarvis.protocol import TurnPhase


class TurnProgress:
    """Announces one turn's phases and records its timeline.

    Args:
        timeline: The turn's timeline, which names the turn.
        channel: Every watching page.
    """

    def __init__(self, timeline: TurnTimeline, channel: ReplyChannel) -> None:
        self.turn = timeline.turn
        self.timeline = timeline
        self._channel = channel
        self._phase = TurnPhase.IDLE

    @property
    def phase(self) -> TurnPhase:
        """The phase last announced."""
        return self._phase

    async def announce(self, phase: TurnPhase, label: str | None = None) -> None:
        """Tell every page the turn is now in `phase`, with an optional label."""
        self._phase = phase
        await self._channel.send(status_message(self.turn, phase, label))

    def settle(self) -> None:
        """Note the turn is idle without telling the pages, as when it is cancelled."""
        self._phase = TurnPhase.IDLE

    def mark(self, name: str) -> None:
        """Note a named moment on the timeline; the first of each name counts."""
        self.timeline.mark(name)

    def end(self, outcome: str | None = None) -> None:
        """Close the timeline, with `outcome` overriding its own; once only."""
        self.timeline.emit(outcome)
