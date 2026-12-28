"""The bridge: holds the browser connections and runs one turn at a time.

It talks to an agent through the `AgentBackend` port (`agent.py`), with
OpenClaw as one adapter (`agent_openclaw.py`, over the `gateway_*` modules,
the only code that knows OpenClaw's API shape). It talks to the speech
service over HTTP only, never by importing `onprem_jarvis.speech`.
"""

from onprem_jarvis.bridge.agent import (
    AgentBackend,
    AgentCapabilities,
    AgentEvent,
    AgentRequest,
    ReplyDelta,
    ReplyFinal,
    RunAborted,
    RunFailed,
    ToolActivity,
)
from onprem_jarvis.bridge.app import build_bridge, main, run_bridge
from onprem_jarvis.bridge.config import BridgeConfig, load_config
from onprem_jarvis.bridge.config_agents import OpenClawSettings
from onprem_jarvis.bridge.exceptions import AgentError

__all__ = [
    "AgentBackend",
    "AgentCapabilities",
    "AgentError",
    "AgentEvent",
    "AgentRequest",
    "BridgeConfig",
    "OpenClawSettings",
    "ReplyDelta",
    "ReplyFinal",
    "RunAborted",
    "RunFailed",
    "ToolActivity",
    "build_bridge",
    "load_config",
    "main",
    "run_bridge",
]
