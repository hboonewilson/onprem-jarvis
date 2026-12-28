"""The agent seam: what the bridge needs from whatever answers a turn.

A backend is chosen by `AGENT_BACKEND` in `app`. OpenClaw (`agent_openclaw`)
is one adapter, any OpenAI-compatible chat server (`agent_openai`) another,
and `agent_echo` needs nothing running. A backend receives an
`AgentRequest` rather than finished text, so each one decides how the brief
prompt and attachments reach its agent (docs/plans/completed/plan-open-source.md,
slice 1).

A run streams `AgentEvent`s: deltas and tool steps, then exactly one terminal
event. Backends raise `AgentError` (or `OperationTimeoutError`) when the agent
cannot be reached.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol, TypeAlias

from onprem_jarvis.protocol import SkillInfo


@dataclass(frozen=True)
class ReplyDelta:
    """New reply text, to append to what was already delivered."""

    text: str


@dataclass(frozen=True)
class ReplyFinal:
    """The complete, authoritative reply text. Terminal."""

    text: str


@dataclass(frozen=True)
class ToolActivity:
    """A tool lifecycle step. Carries the tool name only — never args or results."""

    tool: str
    phase: str


@dataclass(frozen=True)
class RunAborted:
    """The run was aborted. Terminal."""


@dataclass(frozen=True)
class RunFailed:
    """The run failed. Terminal.

    Attributes:
        kind: The backend's error kind, e.g. `timeout`, `refusal`, `unknown`.
        message: The backend's error message; redact before showing anyone.
    """

    kind: str
    message: str


AgentEvent: TypeAlias = ReplyDelta | ReplyFinal | ToolActivity | RunAborted | RunFailed


def is_terminal(event: AgentEvent) -> bool:
    """True when `event` ends its run."""
    return isinstance(event, ReplyFinal | RunAborted | RunFailed)


@dataclass(frozen=True)
class AgentCapabilities:
    """What a backend can do beyond plain text turns.

    Attributes:
        skills: It lists skills (`list_skills`) and honours attached ones.
        files: Its agent can open the attached files and folders by path.
    """

    skills: bool = False
    files: bool = False


@dataclass(frozen=True)
class AgentRequest:
    """One user turn, before any backend shapes it.

    Attributes:
        text: What the user said or typed. Never blank.
        brief: The brief instruction for spoken replies; blank for none.
        skills: Attached skill names the backend listed, in order.
        files: Attached absolute paths; a folder ends in `/`.

    Raises:
        ValueError: If `text` is blank. A turn with nothing to say is a bug in
            the caller, not something to forward to the agent.
    """

    text: str
    brief: str = ""
    skills: tuple[str, ...] = ()
    files: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Refusing to send a message with no user text to the agent.")


class AgentBackend(Protocol):
    """An agent the bridge can talk to.

    The conversation is named by `session_key`, which the bridge owns and
    rotates on End session; a backend keeps or ignores it as it needs.
    """

    @property
    def capabilities(self) -> AgentCapabilities:
        """What this backend offers beyond text turns."""

    async def start(self) -> None:
        """Get ready to serve, failing loudly if the agent cannot be used.

        Raises:
            AgentError: The agent is unreachable or unsuitable.
        """

    async def close(self) -> None:
        """Release connections."""

    async def health(self) -> bool:
        """True when a turn could be served now."""

    async def list_skills(self) -> list[SkillInfo]:
        """The skills a user may attach, by name; empty without `capabilities.skills`.

        Raises:
            AgentError: The agent could not answer.
            OperationTimeoutError: It did not answer in time.
        """

    def send(self, session_key: str, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        """Stream a run's events until a terminal one."""

    async def abort(self, session_key: str) -> None:
        """Abort the session's active run."""
