"""What the agent is asked for one turn: the user's words and their context.

A spoken reply costs roughly 0.077 s of synthesis per character, so a reply
written for a screen is unbearable through a speaker. The primary control is
instructing the agent to answer briefly (`VOICE_BRIEF_PROMPT`, default in
`config.DEFAULT_BRIEF_PROMPT`); `MAX_SPOKEN_CHARS` in the speech service is
only a backstop.

`Briefing` gathers the turn into an `AgentRequest`: the brief prompt, the
user's words, and what they attached from the context tray. How those reach
the agent is the backend's business (OpenClaw prefixes them, in
`agent_openclaw`). The prompt never reaches the browser: the `transcript`
frame carries what the user actually said.

**An uploaded attachment becomes an ordinary path here.** That is the whole
reason no backend had to change for attachments: by the time a request leaves
this module, a file the user sent from a phone and a file the agent already
had look the same.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Protocol

from onprem_jarvis.bridge.agent import AgentRequest
from onprem_jarvis.bridge.exceptions import AttachmentRefusedError
from onprem_jarvis.bridge.file_tree import FileTrees
from onprem_jarvis.bridge.skills import SkillCatalog
from onprem_jarvis.bridge.turn_ports import TurnError
from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.protocol import ErrorCode, TurnContextPayload


class Attachments(Protocol):
    """The slice of `AttachmentStore` a turn needs."""

    def resolve(self, session: str, ids: Sequence[str]) -> tuple[Path, ...]:
        """The paths for `ids`, in the order given."""


class SessionKeys(Protocol):
    """The slice of `VoiceSessions` a turn needs: which conversation it is in."""

    @property
    def current(self) -> str:
        """The key turns are sent to now."""


logger = get_logger(__name__)


class Briefing:
    """Builds the `AgentRequest` for one turn.

    Keeps only the attachments the bridge can vouch for: skills the agent
    listed, and paths inside the Files tab's roots. What it drops is counted
    in `bridge.turn.context.dropped`.

    Args:
        prompt: The brief instruction; blank disables it.
        skills: Checks attached skills; `None` drops them all.
        files: Checks attached files; `None` drops them all.
        attachments: Resolves uploaded attachments to paths; `None` drops
            them all, which is what a bridge with no store does.
        sessions: Which conversation the turn is in, so an upload from
            another one is not found.
    """

    def __init__(
        self,
        prompt: str = "",
        skills: SkillCatalog | None = None,
        files: FileTrees | None = None,
        attachments: Attachments | None = None,
        sessions: SessionKeys | None = None,
    ) -> None:
        self._prompt = prompt.strip()
        self._skills = skills
        self._files = files
        self._attachments = attachments
        self._sessions = sessions

    async def request(self, text: str, context: TurnContextPayload | None = None) -> AgentRequest:
        """The request for `text` with `context` attached.

        Raises:
            ValueError: If `text` is blank, before any skill is looked up.
            TurnError: An attached upload could not be used. Unlike a skill
                or a path, this ends the turn rather than being dropped: the
                user uploaded a file and asked about it, so answering without
                it would be a confident reply about something the agent never
                read.
        """
        request = AgentRequest(text=text, brief=self._prompt)
        context = context or TurnContextPayload()
        skills = await self._skills.resolve(context.skills) if self._skills else []
        files = self._files.resolve(context.files) if self._files and context.files else []
        dropped_skills = len(context.skills) - len(skills)
        dropped_files = len(context.files) - len(files)
        if dropped_skills or dropped_files:
            logger.info(
                "bridge.turn.context.dropped",
                extra=log_fields(skills=dropped_skills, files=dropped_files),
            )
        uploads = self._uploads(context.attachments)
        return replace(request, skills=tuple(skills), files=(*files, *uploads))

    def _uploads(self, ids: Sequence[str]) -> tuple[str, ...]:
        """The paths for attached uploads, or end the turn saying why not.

        Raises:
            TurnError: An id is unknown, from another session, still
                arriving, or the turn's uploads are too large together. The
                store's own message says what to do, so it is passed through.
        """
        if not ids or self._attachments is None or self._sessions is None:
            return ()
        try:
            paths = self._attachments.resolve(self._sessions.current, ids)
        except AttachmentRefusedError as refusal:
            raise TurnError(
                ErrorCode.ATTACHMENT_REFUSED, str(refusal), retryable=False
            ) from refusal
        except ProtocolError as error:
            raise TurnError(ErrorCode.PROTOCOL, str(error), retryable=False) from error
        return tuple(str(path) for path in paths)
