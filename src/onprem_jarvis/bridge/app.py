"""The bridge's composition root: config in, wired service out.

The only place collaborators are constructed. Everything else receives them.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, NamedTuple

import httpx
from websockets.asyncio.server import ServerConnection

from onprem_jarvis.bridge.agent import AgentBackend, AgentCapabilities
from onprem_jarvis.bridge.agent_factory import AgentDeps, build_agent
from onprem_jarvis.bridge.attachment_store import AttachmentStore
from onprem_jarvis.bridge.attachment_uploads import AttachmentUploads
from onprem_jarvis.bridge.brief import Briefing
from onprem_jarvis.bridge.channel import BrowserChannel
from onprem_jarvis.bridge.client_log import ClientLogRelay
from onprem_jarvis.bridge.config import BridgeConfig, load_config
from onprem_jarvis.bridge.exceptions import HistoryError
from onprem_jarvis.bridge.file_sync import FilesFollower
from onprem_jarvis.bridge.file_tree import FileTrees
from onprem_jarvis.bridge.file_watch import watch_roots
from onprem_jarvis.bridge.gateway_connection import GatewayConnector
from onprem_jarvis.bridge.gateway_transport import connect_websocket
from onprem_jarvis.bridge.history import HISTORY_FILE, TurnHistory, sweep_until_stopped
from onprem_jarvis.bridge.history_api import HistoryApi
from onprem_jarvis.bridge.last_reply import LastReply
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.server import BridgeServer, WebSocketSink
from onprem_jarvis.bridge.session import BrowserSession
from onprem_jarvis.bridge.session_liveness import SessionLiveness
from onprem_jarvis.bridge.skills import SkillCatalog
from onprem_jarvis.bridge.speech_factory import build_speech
from onprem_jarvis.bridge.turn import TurnController
from onprem_jarvis.bridge.turn_audience import TurnAudience
from onprem_jarvis.bridge.turn_record import TurnRecorder
from onprem_jarvis.bridge.turn_steps import TurnSteps
from onprem_jarvis.bridge.voice_sessions import STATE_FILE, VoiceSessions
from onprem_jarvis.core.env import parse_env_file
from onprem_jarvis.core.exceptions import ConfigError, JarvisError
from onprem_jarvis.core.log_sink import log_file_settings
from onprem_jarvis.core.observability import configure, get_logger, log_fields
from onprem_jarvis.protocol import CapabilitiesPayload

logger = get_logger(__name__)

SERVICE_NAME: Final = "onprem_jarvis.bridge"
#: src/onprem_jarvis/bridge/app.py -> repo root; overridden by BRIDGE_WEB_ROOT in containers.
DEFAULT_WEB_ROOT: Final = Path(__file__).resolve().parents[3] / "web"
EXIT_OK: Final = 0
EXIT_STARTUP_FAILED: Final = 1
EXIT_BAD_CONFIG: Final = 2


class Bridge(NamedTuple):
    """The wired bridge: what `run_bridge` starts and stops."""

    server: BridgeServer
    agent: AgentBackend
    files: FileTrees | None
    turns: TurnController
    history: TurnHistory | None
    attachments: AttachmentStore | None


def build_bridge(
    config: BridgeConfig,
    http: httpx.AsyncClient,
    *,
    connector: GatewayConnector = connect_websocket,
) -> Bridge:
    """Wire every bridge component from `config`.

    Returns:
        The server and what its connections share (agent, files, turns,
        history, attachments).
    """
    history = _history(config)
    agent = build_agent(config, AgentDeps(connector, http, history))
    speech = build_speech(config, http)
    redactor = _redactor(config)
    sessions = VoiceSessions(config.session_key, _state_file(config))
    skills = SkillCatalog(agent)
    files = FileTrees(config.file_roots, watch=watch_roots) if config.file_roots else None
    attachments = _attachments(config, agent.capabilities)
    briefing = Briefing(
        config.voice_brief_prompt,
        skills if agent.capabilities.skills else None,
        files if agent.capabilities.files else None,
        attachments=attachments,
        sessions=sessions,
    )

    last_reply = LastReply()
    names = attachments.named if attachments is not None else None
    audience = TurnAudience(redactor, TurnRecorder(names), last_reply, history=history)
    steps = TurnSteps(agent, speech, audience, redactor, sessions=sessions, briefing=briefing)
    turns = TurnController(steps, audience, sessions=sessions, attachments=attachments)

    server = BridgeServer(
        web_root=config.web_root,
        port=config.port,
        session_factory=_session_factory(
            turns,
            audience,
            last_reply,
            redactor,
            ready=agent.health,
            skills=skills,
            files=files,
            attachments=attachments,
            sessions=sessions,
            vault_root=str(config.vault_root) if config.vault_root else None,
            capabilities=_capabilities(agent.capabilities, files, attachments),
            max_attachment_bytes=(
                config.attachment_limits.max_bytes if attachments is not None else None
            ),
        ),
        allowed_users=config.allowed_users,
        allowed_origins=config.allowed_origins,
        trust_proxy=config.trust_proxy,
        api=HistoryApi(history, sessions) if history is not None else None,
        name=config.name,
    )
    return Bridge(server, agent, files, turns, history, attachments)


def _capabilities(
    declared: AgentCapabilities, files: FileTrees | None, attachments: AttachmentStore | None
) -> CapabilitiesPayload:
    """What this bridge can actually offer a page, for `hello.ack`.

    A backend may declare files while the bridge has no roots to serve, and
    then the Files tab would be an empty promise: both must hold. Attachments
    need both halves for the same reason, and the backend half is `files`,
    not a capability of its own — an attachment reaches the agent as a path,
    so a backend that cannot open one can do nothing with it.

    Args:
        declared: What the agent backend says it supports.
        files: The Files tab's trees, or `None` when no roots are configured.
        attachments: The attachment store, or `None` when there is no root.

    Returns:
        The capabilities to announce to every page on this bridge.
    """
    return CapabilitiesPayload(
        skills=declared.skills,
        files=declared.files and files is not None,
        attachments=declared.files and attachments is not None,
    )


def _attachments(config: BridgeConfig, declared: AgentCapabilities) -> AttachmentStore | None:
    """The attachment store, or `None` when this bridge takes no attachments.

    Built only when the backend could read one, so no bridge creates a folder
    for files nothing would ever open. Everything an earlier run left is
    swept now: the index is in memory, so those files are unreachable and
    would otherwise sit on the machine.
    """
    if config.attachment_root is None or not declared.files:
        return None
    store = AttachmentStore(config.attachment_root, limits=config.attachment_limits)
    store.sweep()
    return store


def _state_file(config: BridgeConfig) -> Path | None:
    """Where the current voice session key is kept; nowhere without a state directory."""
    return config.state_dir / STATE_FILE if config.state_dir else None


def _redactor(config: BridgeConfig) -> Redactor:
    """Redacts every secret the config holds, should a tool or a server quote one back."""
    gateway_token = config.openclaw.gateway_token if config.openclaw else ""
    api_key = config.openai.api_key if config.openai else ""
    speech_key = config.speech_openai.api_key if config.speech_openai else ""
    return Redactor(literals=[gateway_token, api_key, speech_key, config.speech_api_token])


def _history(config: BridgeConfig) -> TurnHistory | None:
    """The turn history in the state directory; without one, or if it cannot open, none."""
    if config.state_dir is None:
        return None
    try:
        return TurnHistory.open(config.state_dir / HISTORY_FILE, now=lambda: datetime.now(UTC))
    except HistoryError:
        # Voice turns do not depend on it: serve on without past sessions.
        logger.exception("bridge.history.unavailable")
        return None


def _session_factory(
    turns: TurnController,
    audience: TurnAudience,
    replies: LastReply,
    redactor: Redactor,
    *,
    ready: Callable[[], Awaitable[bool]],
    skills: SkillCatalog,
    files: FileTrees | None,
    attachments: AttachmentStore | None = None,
    sessions: VoiceSessions | None = None,
    vault_root: str | None = None,
    capabilities: CapabilitiesPayload | None = None,
    max_attachment_bytes: int | None = None,
) -> Callable[[ServerConnection], BrowserSession]:
    """One `BrowserSession` per connection, all sharing the turns, audience and last reply.

    Each connection gets its own channel, liveness, client-log rate limit,
    Files follower and uploads.
    """

    def session_factory(connection: ServerConnection) -> BrowserSession:
        sink = WebSocketSink(connection)
        channel = BrowserChannel(sink, redactor)
        return BrowserSession(
            connection,
            turns,
            channel,
            sink=sink,
            audience=audience,
            replies=replies,
            liveness=SessionLiveness(channel, ready),
            client_log=ClientLogRelay(),
            skills=skills,
            files=FilesFollower(files, channel) if files is not None else None,
            uploads=(
                AttachmentUploads(attachments, channel, sessions=sessions)
                if attachments is not None and sessions is not None
                else None
            ),
            vault_root=vault_root,
            capabilities=capabilities,
            max_attachment_bytes=max_attachment_bytes,
        )

    return session_factory


async def _watch_files(files: FileTrees, stop: asyncio.Event) -> None:
    """Keep the Files tab's trees current, reporting a failure rather than dying quietly.

    A watcher that stops leaves the tab serving a snapshot that silently never
    changes, and an exception left in the task is observed only at shutdown.
    Voice turns do not depend on it, so the bridge keeps serving either way.
    """
    try:
        await files.run(stop)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.exception("bridge.files.watch.failed", extra=log_fields(error=type(error).__name__))


async def run_bridge(
    config: BridgeConfig, stop: asyncio.Event, *, connector: GatewayConnector = connect_websocket
) -> None:
    """Start the agent backend — failing loudly if it cannot serve — then serve.

    Raises:
        AgentError: The agent is unreachable or unsuitable, e.g. the OpenClaw
            gateway refused us or lacks a required method or event.
    """
    async with httpx.AsyncClient() as http:
        bridge = build_bridge(config, http, connector=connector)
        await bridge.agent.start()
        files = bridge.files
        background = []
        if files is not None:
            background.append(asyncio.create_task(_watch_files(files, stop)))
        if bridge.history is not None:
            background.append(asyncio.create_task(sweep_until_stopped(bridge.history, stop)))
        try:
            await bridge.server.serve(stop)
        finally:
            await bridge.turns.shutdown()
            for task in background:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await bridge.agent.close()


async def _serve_until_signalled(config: BridgeConfig) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    await run_bridge(config, stop)


def _install_observability() -> str | None:
    """Install logging, tracing and metrics from the process environment.

    `LOG_FILE` adds a durable JSON log on a bind-mounted host directory, so
    the record outlives the container (`core.log_sink`). An unusable value is
    reported rather than ignored: a log nobody notices is missing is the
    failure this sink exists to prevent.

    Returns:
        `None` once installed, or the operator-facing problem with `LOG_FILE`,
        in which case only the stream handler is installed.
    """
    level = os.environ.get("LOG_LEVEL", "INFO")
    try:
        log_file = log_file_settings(os.environ)
    except ConfigError as error:
        configure(SERVICE_NAME, level=level)
        return str(error)
    configure(SERVICE_NAME, level=level, log_file=log_file)
    if log_file is not None:
        logger.info("bridge.log.file.enabled", extra=log_fields(path=str(log_file.path)))
    return None


def main() -> int:
    """Run the bridge. `.env` values are overridden by real environment variables.

    Returns:
        A process exit code: 0 on clean stop, 1 if startup failed, 2 on bad config.
    """
    problem = _install_observability()
    if problem is not None:
        logger.error("bridge.config.invalid", extra=log_fields(problem=problem))
        return EXIT_BAD_CONFIG
    try:
        env = {**parse_env_file(Path(os.environ.get("BRIDGE_ENV_FILE", ".env"))), **os.environ}
        web_root = Path(env.get("BRIDGE_WEB_ROOT") or DEFAULT_WEB_ROOT)
        config = load_config(env, web_root=web_root)
    except ConfigError as error:
        logger.error("bridge.config.invalid", extra=log_fields(problem=str(error)))
        return EXIT_BAD_CONFIG
    try:
        asyncio.run(_serve_until_signalled(config))
    except JarvisError as error:
        logger.error(
            "bridge.startup.failed",
            extra=log_fields(error=type(error).__name__, problem=str(error)),
        )
        return EXIT_STARTUP_FAILED
    return EXIT_OK
