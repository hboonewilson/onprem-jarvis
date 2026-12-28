"""Builds the agent backend `AGENT_BACKEND` names, from the config and shared parts.

Split from `app`, the composition root. A new backend is one factory here and
one entry in `AGENT_FACTORIES`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from importlib.metadata import PackageNotFoundError, version
from typing import Final, NamedTuple

import httpx

from onprem_jarvis.bridge.agent import AgentBackend
from onprem_jarvis.bridge.agent_echo import EchoAgent
from onprem_jarvis.bridge.agent_openai import Exchange, OpenAIAgent
from onprem_jarvis.bridge.agent_openclaw import OpenClawAgent
from onprem_jarvis.bridge.config import BridgeConfig
from onprem_jarvis.bridge.config_agents import AgentKind
from onprem_jarvis.bridge.exceptions import HistoryError
from onprem_jarvis.bridge.gateway_client import GatewayClient
from onprem_jarvis.bridge.gateway_connection import GatewayConnector
from onprem_jarvis.bridge.history import ANSWERED, TurnHistory
from onprem_jarvis.core.exceptions import ConfigError
from onprem_jarvis.core.observability import get_logger

logger = get_logger(__name__)


def _client_version() -> str:
    try:
        return version("onprem-jarvis")
    except PackageNotFoundError:  # pragma: no cover - only outside an install
        return "0.0.0+unknown"


class AgentDeps(NamedTuple):
    """What an agent factory may build its backend from, besides the config."""

    connector: GatewayConnector
    http: httpx.AsyncClient
    history: TurnHistory | None


#: Builds one agent backend from the config.
AgentFactory = Callable[[BridgeConfig, AgentDeps], AgentBackend]


def _openclaw_agent(config: BridgeConfig, deps: AgentDeps) -> AgentBackend:
    settings = config.openclaw
    if settings is None:  # pragma: no cover - BridgeConfig refuses this combination
        raise ConfigError("AGENT_BACKEND=openclaw needs the OPENCLAW_* settings.")
    gateway = GatewayClient(
        deps.connector,
        url=settings.gateway_url,
        token=settings.gateway_token,
        version=_client_version(),
    )
    return OpenClawAgent(gateway)


def _echo_agent(_config: BridgeConfig, _deps: AgentDeps) -> AgentBackend:
    return EchoAgent()


def _openai_agent(config: BridgeConfig, deps: AgentDeps) -> AgentBackend:
    if config.openai is None:  # pragma: no cover - BridgeConfig refuses this combination
        raise ConfigError("AGENT_BACKEND=openai needs the OPENAI_* settings.")
    return OpenAIAgent(
        deps.http, config.openai, name=config.name, past=answered_exchanges(deps.history)
    )


def answered_exchanges(history: TurnHistory | None) -> Callable[[str], list[Exchange]]:
    """A session's answered exchanges from the turn history, for a chat backend's memory."""

    def past(session_key: str) -> list[Exchange]:
        if history is None:
            return []
        try:
            turns = history.turns(session_key) or []
        except HistoryError:
            logger.exception("bridge.agent.history.unreadable")
            return []
        return [(t.heard, t.reply) for t in turns if t.outcome == ANSWERED and t.reply]

    return past


#: Builds the backend `AGENT_BACKEND` names. A new backend is one entry here.
AGENT_FACTORIES: Final[Mapping[AgentKind, AgentFactory]] = {
    "openclaw": _openclaw_agent,
    "echo": _echo_agent,
    "openai": _openai_agent,
}


def build_agent(config: BridgeConfig, deps: AgentDeps) -> AgentBackend:
    """The backend `config.agent_backend` names."""
    return AGENT_FACTORIES[config.agent_backend](config, deps)
