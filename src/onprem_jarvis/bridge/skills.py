"""The Skills tab: which skills the user may attach to a turn.

The list comes from the agent backend (`AgentBackend.list_skills`), which
decides what its agent can use; this catalog remembers it so each turn's
attached skills can be checked against it before they are sent.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, Protocol

from onprem_jarvis.bridge.exceptions import AgentError
from onprem_jarvis.bridge.turn_ports import ReplyChannel
from onprem_jarvis.core.exceptions import OperationTimeoutError
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import Error, ErrorCode, ErrorPayload, SkillInfo, Skills, SkillsPayload

logger = get_logger(__name__)

SKILLS_UNAVAILABLE: Final = ErrorPayload(
    code=ErrorCode.SKILLS_UNAVAILABLE,
    message="Could not load skills from the agent. Try refresh.",
    retryable=True,
)


class SkillSource(Protocol):
    """The slice of `AgentBackend` the catalog needs."""

    async def list_skills(self) -> list[SkillInfo]:
        """The skills a user may attach."""


class SkillCatalog:
    """The usable skills, listed on request and kept to check turns against.

    Shared by every browser connection.

    Args:
        source: The agent backend that lists its skills.
    """

    def __init__(self, source: SkillSource) -> None:
        self._source = source
        self._names: frozenset[str] | None = None

    @traced
    async def refresh(self) -> list[SkillInfo]:
        """List the usable skills again.

        Raises:
            AgentError: The agent could not answer.
            OperationTimeoutError: It did not answer in time.
        """
        skills = await self._source.list_skills()
        self._names = frozenset(skill.name for skill in skills)
        logger.info("bridge.skills.listed", extra=log_fields(skills=len(skills)))
        return skills

    async def resolve(self, names: Sequence[str]) -> list[str]:
        """The attached skills the agent can use, in order, once each.

        Unknown names are dropped, never sent: a stale page must not make the
        agent error. If the skills cannot be listed, all are
        dropped and the turn goes ahead without them.
        """
        if not names:
            return []
        if self._names is None:
            try:
                await self.refresh()
            except (AgentError, OperationTimeoutError) as error:
                logger.warning(
                    "bridge.skills.unavailable", extra=log_fields(error=type(error).__name__)
                )
        known = self._names or frozenset()
        return [name for name in dict.fromkeys(names) if name in known]


async def answer_skills_list(catalog: SkillCatalog, channel: ReplyChannel) -> None:
    """Answer `skills.list`: the skills, or a retryable error."""
    try:
        skills = await catalog.refresh()
    except (AgentError, OperationTimeoutError) as error:
        logger.warning("bridge.skills.unavailable", extra=log_fields(error=type(error).__name__))
        await channel.send(Error(payload=SKILLS_UNAVAILABLE))
        return
    await channel.send(Skills(payload=SkillsPayload(skills=skills)))
