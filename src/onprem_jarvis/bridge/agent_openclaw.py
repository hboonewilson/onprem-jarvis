"""OpenClaw as an agent backend: the `GatewayClient` behind the agent seam.

Everything OpenClaw-specific about a turn lives here:

- `chat.send` has no system-prompt field, so the brief instruction is
  **prefixed to the message** (docs/design/design-bridge-brief-prompt.md).
- Attached skills go in as `$name` references, which OpenClaw resolves
  wherever they appear (checked live, 2026-10-16), exactly as it resolves
  Telegram's `/skill`. Attached paths go in as a list the agent opens itself.
- The Skills tab's list comes from `skills.status`, filtered to the skills
  this agent can use and the user may invoke. Only name and description leave
  this module: never file paths or install details.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Mapping
from typing import Any, Final

from onprem_jarvis.bridge.agent import AgentCapabilities, AgentEvent, AgentRequest
from onprem_jarvis.bridge.gateway_client import GatewayClient
from onprem_jarvis.protocol import SkillInfo

_SEPARATOR: Final = "\n\n"
#: Introduces the attached paths in the agent-bound message; a folder ends in `/`.
FILES_HEADING: Final = "Files and folders for this turn:"
#: What OpenClaw's `$name` lookup matches; an all-caps name reads as `$HOME`.
_REFERENCE: Final = re.compile(r"^(?=.*[a-z])[-A-Za-z0-9_]{1,64}$")
_HIDDEN_FLAGS: Final = ("disabled", "blockedByAllowlist", "blockedByAgentFilter")


def prefix_brief(prompt: str, text: str) -> str:
    """Prefix the brief instruction to one message.

    Args:
        prompt: The brief instruction. Blank leaves `text` unchanged.
        text: The rest of the message.

    Returns:
        The trimmed prompt, a blank line, and `text`; or `text` alone.
    """
    instruction = prompt.strip()
    return f"{instruction}{_SEPARATOR}{text}" if instruction else text


def openclaw_message(request: AgentRequest) -> str:
    """The `chat.send` text for `request`.

    The brief prompt, then the skills as `$name` references, then the files
    and folders, then the user's words.
    """
    parts = [" ".join(f"${name}" for name in request.skills)] if request.skills else []
    if request.files:
        parts.append("\n".join([FILES_HEADING, *(f"- {path}" for path in request.files)]))
    return prefix_brief(request.brief, _SEPARATOR.join([*parts, request.text]))


def _usable(entry: object) -> SkillInfo | None:
    if not isinstance(entry, Mapping):
        return None
    name = entry.get("name")
    if not isinstance(name, str) or not _REFERENCE.match(name):
        return None
    if entry.get("eligible") is not True or entry.get("userInvocable") is False:
        return None
    if any(entry.get(flag) is True for flag in _HIDDEN_FLAGS):
        return None
    description = entry.get("description")
    return SkillInfo(name=name, description=description if isinstance(description, str) else "")


def usable_skills(status: Mapping[str, Any]) -> list[SkillInfo]:
    """The skills a user may attach, by name, from a `skills.status` result."""
    entries = status.get("skills")
    found = [_usable(entry) for entry in entries] if isinstance(entries, list) else []
    by_name = {skill.name: skill for skill in reversed(found) if skill is not None}
    return sorted(by_name.values(), key=lambda skill: skill.name)


class OpenClawAgent:
    """The OpenClaw gateway as an `AgentBackend`, with skills and files.

    Args:
        gateway: The connected-on-demand gateway client.
    """

    capabilities: Final = AgentCapabilities(skills=True, files=True)

    def __init__(self, gateway: GatewayClient) -> None:
        self._gateway = gateway

    async def start(self) -> None:
        """Connect now, so a missing capability fails the bridge at startup.

        Raises:
            GatewayError: The gateway is unreachable, refused us, or lacks a
                required method or event.
        """
        await self._gateway.connect()

    async def close(self) -> None:
        """Close the gateway connection."""
        await self._gateway.close()

    async def health(self) -> bool:
        """True when the gateway is reachable and reports itself healthy."""
        return await self._gateway.health()

    async def list_skills(self) -> list[SkillInfo]:
        """The usable skills, from `skills.status`.

        Raises:
            GatewayError: The gateway could not answer.
            OperationTimeoutError: It did not answer in time.
        """
        return usable_skills(await self._gateway.skills_status())

    def send(self, session_key: str, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        """Send the composed message and stream the run's events."""
        return self._gateway.send(session_key, openclaw_message(request))

    async def abort(self, session_key: str) -> None:
        """Abort the session's active run."""
        await self._gateway.abort(session_key)
