"""Tests for the bridge composition root."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import runpy
import stat
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from onprem_jarvis.bridge import app, server
from onprem_jarvis.bridge.agent_echo import EchoAgent
from onprem_jarvis.bridge.agent_factory import answered_exchanges
from onprem_jarvis.bridge.agent_openai import OpenAIAgent
from onprem_jarvis.bridge.app import build_bridge, main, run_bridge
from onprem_jarvis.bridge.attachment_limits import AttachmentLimits
from onprem_jarvis.bridge.config import DEFAULT_BRIEF_PROMPT, BridgeConfig
from onprem_jarvis.bridge.config_agents import OpenAISettings, OpenClawSettings
from onprem_jarvis.bridge.exceptions import GatewayCapabilityError, HistoryError
from onprem_jarvis.bridge.history import HISTORY_FILE, TurnHistory
from onprem_jarvis.bridge.session import BrowserSession
from onprem_jarvis.core.log_sink import LogFileSettings
from onprem_jarvis.protocol import CapabilitiesPayload, TurnPhase, TurnRecordPayload

from .fake_gateway import FakeConnector, FakeGatewayTransport, hello_ok_payload

TOKEN = "tok-abcdef123456"


def config(web_root: Path, **overrides: Any) -> BridgeConfig:
    on_openclaw = overrides.get("agent_backend", "openclaw") == "openclaw"
    overrides.setdefault(
        "openclaw",
        OpenClawSettings(gateway_url="ws://127.0.0.1:18789", gateway_token=TOKEN)
        if on_openclaw
        else None,
    )
    return BridgeConfig(
        port=8080,
        session_key="agent:main:voice",
        voice_brief_prompt=DEFAULT_BRIEF_PROMPT,
        stt_url="http://speech.test/v1/audio/transcriptions",
        tts_url="http://speech.test/v1/audio/speech",
        tts_voice="Aiden",
        web_root=web_root,
        allowed_users=frozenset({"me@example.com"}),
        **overrides,
    )


def env_file(tmp_path: Path, **overrides: str) -> Path:
    values = {
        "BRIDGE_PORT": "8080",
        "OPENCLAW_GATEWAY_URL": "http://127.0.0.1:18789",
        "OPENCLAW_GATEWAY_TOKEN": TOKEN,
        "OPENCLAW_SESSION_KEY": "agent:main:voice",
        "STT_URL": "http://127.0.0.1:8090/v1/audio/transcriptions",
        "TTS_URL": "http://127.0.0.1:8090/v1/audio/speech",
        "BRIDGE_WEB_ROOT": str(tmp_path),
        "BRIDGE_ALLOWED_USERS": "me@example.com",
        **overrides,
    }
    path = tmp_path / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    return path


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record `configure` calls instead of installing process-wide OTel globals."""
    services: list[str] = []
    monkeypatch.setattr(app, "configure", lambda name, **_: services.append(name))
    return services


@pytest.fixture
def no_listen(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    @contextlib.asynccontextmanager
    async def fake_serve(handler: Any, host: str, port: int, **kwargs: Any) -> AsyncIterator[None]:
        seen.update(host=host, port=port)
        yield None

    monkeypatch.setattr(server, "serve", fake_serve)
    return seen


def test_build_bridge_session_factory_builds_a_browser_session(tmp_path: Path) -> None:
    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(config(tmp_path), http, connector=FakeConnector())
            return bridge.server._factory(object())  # type: ignore[arg-type]

    assert isinstance(asyncio.run(scenario()), BrowserSession)


def test_each_session_tells_the_page_the_configured_vault_root(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()

    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            bridge_config = config(tmp_path, file_roots=(vault,), vault_root=vault)
            bridge = build_bridge(bridge_config, http, connector=FakeConnector())
            return bridge.server._factory(object())  # type: ignore[arg-type]

    assert asyncio.run(scenario())._vault_root == str(vault)


def test_every_connection_shares_the_one_turn_controller(tmp_path: Path) -> None:
    """A turn belongs to the bridge, so it outlives the page that started it."""

    async def scenario() -> tuple[Any, Any]:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(config(tmp_path), http, connector=FakeConnector())
            first = bridge.server._factory(object())  # type: ignore[arg-type]
            second = bridge.server._factory(object())  # type: ignore[arg-type]
            return first, second

    first, second = asyncio.run(scenario())

    assert first._turns is second._turns
    assert first._audience is second._audience
    assert first._sink is not second._sink


def test_run_bridge_stops_the_turn_in_flight_when_it_stops(
    tmp_path: Path, no_listen: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped: list[bool] = []

    async def shutdown(self: Any) -> None:
        stopped.append(True)

    monkeypatch.setattr(app.TurnController, "shutdown", shutdown)
    stop = asyncio.Event()
    stop.set()

    asyncio.run(run_bridge(config(tmp_path), stop, connector=FakeConnector(FakeGatewayTransport())))

    assert stopped == [True]


def test_run_bridge_connects_gateway_first_then_serves(
    tmp_path: Path, no_listen: dict[str, Any]
) -> None:
    gateway = FakeGatewayTransport()
    stop = asyncio.Event()
    stop.set()

    asyncio.run(run_bridge(config(tmp_path), stop, connector=FakeConnector(gateway)))

    assert gateway.methods()[0] == "connect"
    assert gateway.closed
    assert no_listen == {"host": "127.0.0.1", "port": 8080}


def test_build_bridge_without_file_roots_has_no_files_tab(tmp_path: Path) -> None:
    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            return build_bridge(config(tmp_path), http, connector=FakeConnector()).files

    assert asyncio.run(scenario()) is None


def session_capabilities(bridge_config: BridgeConfig) -> Any:
    """What a page connecting to a bridge built from `bridge_config` is told it can use."""

    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(bridge_config, http, connector=FakeConnector())
            return bridge.server._factory(object())._capabilities  # type: ignore[arg-type]

    return asyncio.run(scenario())


def test_openclaw_with_file_roots_offers_both_skills_and_files(tmp_path: Path) -> None:
    roots = tmp_path / "notes"
    roots.mkdir()

    assert session_capabilities(config(tmp_path, file_roots=(roots,))) == CapabilitiesPayload(
        skills=True, files=True
    )


def test_a_backend_declaring_files_without_roots_does_not_offer_the_files_tab(
    tmp_path: Path,
) -> None:
    """A tab with no root to show is an empty promise, so the page never sees it."""
    assert session_capabilities(config(tmp_path)) == CapabilitiesPayload(skills=True, files=False)


def test_echo_offers_neither_skills_nor_files(tmp_path: Path) -> None:
    roots = tmp_path / "notes"
    roots.mkdir()
    echo = config(tmp_path, agent_backend="echo", file_roots=(roots,))

    assert session_capabilities(echo) == CapabilitiesPayload(skills=False, files=False)


def test_run_bridge_with_file_roots_watches_them_until_stopped(
    tmp_path: Path, no_listen: dict[str, Any]
) -> None:
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("x")
    stop = asyncio.Event()
    stop.set()
    roots = (tmp_path / "notes",)

    bridge_config = config(tmp_path, file_roots=roots)

    asyncio.run(run_bridge(bridge_config, stop, connector=FakeConnector(FakeGatewayTransport())))

    assert no_listen["port"] == 8080


def test_run_bridge_reports_a_watcher_that_dies(
    tmp_path: Path, no_listen: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    """A dead watcher degrades the Files tab, so it must say so and keep serving.

    Found on the Pi 2026-10-17: the watcher raised at startup, the exception
    sat unobserved in its task, and the Files tab silently never updated.
    """
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("x")
    roots = (tmp_path / "notes",)

    async def exploding_watch(*_: Any, **__: Any) -> AsyncIterator[set[str]]:
        raise PermissionError("Permission denied (os error 13)")
        yield set()  # pragma: no cover - unreachable, makes this a generator

    monkeypatch_target = app
    original = monkeypatch_target.watch_roots
    monkeypatch_target.watch_roots = exploding_watch  # type: ignore[assignment]

    async def scenario() -> None:
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.05)
            stop.set()

        await asyncio.gather(
            run_bridge(
                config(tmp_path, file_roots=roots),
                stop,
                connector=FakeConnector(FakeGatewayTransport()),
            ),
            stop_soon(),
        )

    try:
        with caplog.at_level(logging.ERROR):
            asyncio.run(scenario())
    finally:
        monkeypatch_target.watch_roots = original  # type: ignore[assignment]

    assert "bridge.files.watch.failed" in {record.msg for record in caplog.records}
    assert no_listen["port"] == 8080, "the bridge still served"


def test_run_bridge_gateway_lacking_capability_fails_before_serving(
    tmp_path: Path, no_listen: dict[str, Any]
) -> None:
    gateway = FakeGatewayTransport()
    hello = hello_ok_payload()
    hello["features"]["methods"] = ["chat.send"]
    gateway.handlers["connect"] = lambda _: (True, hello)

    with pytest.raises(GatewayCapabilityError):
        asyncio.run(run_bridge(config(tmp_path), asyncio.Event(), connector=FakeConnector(gateway)))
    assert no_listen == {}


def test_main_loads_env_file_and_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured: list[str]
) -> None:
    seen: list[BridgeConfig] = []

    async def fake_run(cfg: BridgeConfig, stop: asyncio.Event) -> None:
        seen.append(cfg)

    monkeypatch.setattr(app, "run_bridge", fake_run)
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(env_file(tmp_path)))

    assert main() == 0
    assert configured == ["onprem_jarvis.bridge"]
    assert seen[0].openclaw == OpenClawSettings(
        gateway_url="ws://127.0.0.1:18789", gateway_token=TOKEN
    )
    assert seen[0].web_root == tmp_path


def test_main_environment_overrides_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[BridgeConfig] = []

    async def fake_run(cfg: BridgeConfig, stop: asyncio.Event) -> None:
        seen.append(cfg)

    monkeypatch.setattr(app, "run_bridge", fake_run)
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(env_file(tmp_path)))
    monkeypatch.setenv("TTS_VOICE", "Ryan")

    assert main() == 0
    assert seen[0].tts_voice == "Ryan"


def test_main_bad_config_exits_2_without_leaking_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, logs: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(env_file(tmp_path, BRIDGE_PORT="nope")))

    assert main() == 2
    assert "bridge.config.invalid" in logs.messages
    assert TOKEN not in logs.text


def test_main_log_file_set_installs_the_durable_sink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`LOG_FILE` is how the bridge's log survives a container rebuild."""
    installed: list[Any] = []

    async def fake_run(cfg: BridgeConfig, stop: asyncio.Event) -> None:
        return None

    monkeypatch.setattr(app, "configure", lambda name, **kw: installed.append(kw.get("log_file")))
    monkeypatch.setattr(app, "run_bridge", fake_run)
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(env_file(tmp_path)))
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "bridge.log"))

    assert main() == 0
    assert installed == [LogFileSettings(tmp_path / "bridge.log")]


def test_main_unset_log_file_installs_no_sink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sink is opt-in: an existing deployment keeps logging as it did."""
    installed: list[Any] = []

    async def fake_run(cfg: BridgeConfig, stop: asyncio.Event) -> None:
        return None

    monkeypatch.setattr(app, "configure", lambda name, **kw: installed.append(kw.get("log_file")))
    monkeypatch.setattr(app, "run_bridge", fake_run)
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(env_file(tmp_path)))
    monkeypatch.delenv("LOG_FILE", raising=False)

    assert main() == 0
    assert installed == [None]


def test_main_unusable_log_file_exits_2_and_names_the_variable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    logs: pytest.LogCaptureFixture,
    configured: list[str],
) -> None:
    # A log that is silently not written is the failure this whole change
    # exists to prevent, so a bad path must stop the bridge, loudly.
    async def unreached(cfg: BridgeConfig, stop: asyncio.Event) -> None:
        raise AssertionError("the bridge must not start with an unusable log file")

    monkeypatch.setattr(app, "run_bridge", unreached)
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(env_file(tmp_path)))
    monkeypatch.setenv("LOG_FILE", "logs/bridge.log")

    assert main() == 2
    (record,) = [r for r in logs.records if r.getMessage() == "bridge.config.invalid"]
    assert "LOG_FILE" in getattr(record, "problem", "")


def test_main_gateway_failure_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, logs: pytest.LogCaptureFixture
) -> None:
    async def failing_run(cfg: BridgeConfig, stop: asyncio.Event) -> None:
        raise GatewayCapabilityError("gateway lacks chat.abort")

    monkeypatch.setattr(app, "run_bridge", failing_run)
    monkeypatch.setenv("BRIDGE_ENV_FILE", str(env_file(tmp_path)))

    assert main() == 1
    assert "bridge.startup.failed" in logs.messages


def test_module_entry_point_exits_with_main_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app, "main", lambda: 7)

    with pytest.raises(SystemExit) as exited:
        runpy.run_module("onprem_jarvis.bridge", run_name="__main__")

    assert exited.value.code == 7


def test_build_bridge_redacts_the_speech_token_too(tmp_path: Path) -> None:
    """A speech token can be quoted back by a tool, like the gateway token."""
    speech_token = "speech-tok-abcdef123456"

    async def scenario() -> str:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(
                config(tmp_path, speech_api_token=speech_token), http, connector=FakeConnector()
            )
            session = bridge.server._factory(object())  # type: ignore[arg-type]
            return session._channel._redactor.redact(  # type: ignore[attr-defined]
                f"token is {speech_token} and {TOKEN}"
            )

    redacted = asyncio.run(scenario())

    assert speech_token not in redacted
    assert TOKEN not in redacted


def test_build_bridge_without_a_state_dir_keeps_no_history(tmp_path: Path) -> None:
    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            return build_bridge(config(tmp_path), http, connector=FakeConnector()).history

    assert asyncio.run(scenario()) is None


def test_build_bridge_with_a_state_dir_keeps_history_and_answers_the_api(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    state.mkdir()

    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            return build_bridge(config(tmp_path, state_dir=state), http, connector=FakeConnector())

    bridge = asyncio.run(scenario())

    assert bridge.history is not None
    assert (state / "history.sqlite3").exists()
    answer = bridge.server._api.answer("/api/sessions")
    assert answer is not None and answer.status == 200


def test_a_history_that_cannot_open_is_reported_and_the_bridge_goes_on(
    tmp_path: Path, logs: pytest.LogCaptureFixture
) -> None:
    missing = tmp_path / "no-such-dir"

    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            return build_bridge(
                config(tmp_path, state_dir=missing), http, connector=FakeConnector()
            )

    assert asyncio.run(scenario()).history is None
    assert "bridge.history.unavailable" in logs.messages


def test_run_bridge_sweeps_the_history_when_it_starts(
    tmp_path: Path, no_listen: dict[str, Any], logs: pytest.LogCaptureFixture
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    stop = asyncio.Event()

    async def scenario() -> None:
        async def stop_soon() -> None:
            while "bridge.history.swept" not in logs.messages:
                await asyncio.sleep(0)
            stop.set()

        running = asyncio.gather(
            run_bridge(
                config(tmp_path, state_dir=state),
                stop,
                connector=FakeConnector(FakeGatewayTransport()),
            ),
            stop_soon(),
        )
        await asyncio.wait_for(running, timeout=5)

    asyncio.run(scenario())

    assert "bridge.history.swept" in logs.messages


def test_run_bridge_on_echo_serves_without_dialling_a_gateway(
    tmp_path: Path, no_listen: dict[str, Any]
) -> None:
    connector = FakeConnector()
    stop = asyncio.Event()
    stop.set()
    echo = config(tmp_path, agent_backend="echo")

    asyncio.run(run_bridge(echo, stop, connector=connector))

    assert connector.urls == []
    assert no_listen == {"host": "127.0.0.1", "port": 8080}


def test_build_bridge_on_echo_uses_the_echo_agent(tmp_path: Path) -> None:
    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            echo = config(tmp_path, agent_backend="echo")
            return build_bridge(echo, http, connector=FakeConnector()).agent

    assert isinstance(asyncio.run(scenario()), EchoAgent)


OPENAI_KEY = "sk-openai-abcdef123456"


def openai_config(web_root: Path, **overrides: Any) -> BridgeConfig:
    settings = OpenAISettings(base_url="http://llm.test/v1", model="tiny", api_key=OPENAI_KEY)
    return config(web_root, agent_backend="openai", openai=settings, **overrides)


def test_build_bridge_on_openai_uses_the_chat_server_and_redacts_its_key(tmp_path: Path) -> None:
    async def scenario() -> tuple[Any, str]:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(openai_config(tmp_path), http, connector=FakeConnector())
            session = bridge.server._factory(object())  # type: ignore[arg-type]
            redacted = session._channel._redactor.redact(f"key {OPENAI_KEY}")  # type: ignore[attr-defined]
            return bridge.agent, redacted

    agent, redacted = asyncio.run(scenario())

    assert isinstance(agent, OpenAIAgent)
    assert OPENAI_KEY not in redacted


def test_the_chat_servers_memory_starts_from_the_answered_turns_in_the_history(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    state.mkdir()
    store = TurnHistory.open(state / HISTORY_FILE, now=lambda: datetime.now(UTC))
    turn = {"phase": TurnPhase.IDLE, "label": "Ready"}
    store.save(
        "openai", TurnRecordPayload(turn="t-1", heard="hi", reply="Hello.", answered=True, **turn)
    )
    store.save("openai", TurnRecordPayload(turn="t-2", heard="and?", reply="And", **turn))

    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            return build_bridge(
                openai_config(tmp_path, state_dir=state), http, connector=FakeConnector()
            ).agent

    agent = asyncio.run(scenario())

    assert agent.conversation("openai") == [("hi", "Hello.")]
    assert agent.conversation("openai-20261021-120000") == []


def test_the_chat_servers_memory_without_a_history_starts_empty(tmp_path: Path) -> None:
    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            return build_bridge(openai_config(tmp_path), http, connector=FakeConnector()).agent

    assert asyncio.run(scenario()).conversation("openai") == []


def test_an_unreadable_history_leaves_the_chat_servers_memory_empty(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken:
        def turns(self, _key: str) -> None:
            raise HistoryError("disk gone")

    past = answered_exchanges(Broken())  # type: ignore[arg-type]

    assert past("openai") == []
    assert "bridge.agent.history.unreadable" in caplog.text


def test_a_bridge_with_an_attachment_root_offers_attachments(tmp_path: Path) -> None:
    roots = tmp_path / "notes"
    roots.mkdir()
    with_store = config(tmp_path, file_roots=(roots,), attachment_root=tmp_path / "uploads")

    assert session_capabilities(with_store) == CapabilitiesPayload(
        skills=True, files=True, attachments=True
    )


def test_a_bridge_without_an_attachment_root_offers_no_attachments(tmp_path: Path) -> None:
    roots = tmp_path / "notes"
    roots.mkdir()

    assert session_capabilities(config(tmp_path, file_roots=(roots,))).attachments is False


def test_a_backend_that_cannot_read_files_is_offered_no_attachments(tmp_path: Path) -> None:
    """An attachment reaches the agent as a path, so a backend that cannot
    open a path can do nothing with one. The paperclip would upload a file
    the agent then ignores."""
    echo = config(tmp_path, agent_backend="echo", attachment_root=tmp_path / "uploads")

    assert session_capabilities(echo).attachments is False


def test_building_the_bridge_creates_the_attachment_root_closed(tmp_path: Path) -> None:
    root = tmp_path / "uploads"

    async def scenario() -> None:
        async with httpx.AsyncClient() as http:
            build_bridge(config(tmp_path, attachment_root=root), http, connector=FakeConnector())

    asyncio.run(scenario())

    assert stat.S_IMODE(root.stat().st_mode) == 0o700


def test_building_the_bridge_sweeps_what_an_earlier_run_left_behind(tmp_path: Path) -> None:
    """The index is in memory, so files from a bridge that was killed are
    unreachable: they would sit on the machine until someone noticed."""
    root = tmp_path / "uploads"
    (root / "id000001").mkdir(parents=True)
    orphan = root / "id000001" / "left-behind.pdf"
    orphan.write_bytes(b"from a run that died")

    async def scenario() -> None:
        async with httpx.AsyncClient() as http:
            build_bridge(config(tmp_path, attachment_root=root), http, connector=FakeConnector())

    asyncio.run(scenario())

    assert not orphan.exists()
    assert list(root.iterdir()) == []


def test_ending_a_session_deletes_that_sessions_attachments(tmp_path: Path) -> None:
    """End session starts a fresh conversation, and the files belonged to the
    old one. Keeping them would leave the user's files on the machine after
    the conversation they were part of is gone."""
    root = tmp_path / "uploads"

    async def scenario() -> Path:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(
                config(tmp_path, attachment_root=root), http, connector=FakeConnector()
            )
            store = bridge.attachments
            assert store is not None
            accepted = store.offer("agent:main:voice", name="notes.md", declared_bytes=2)
            store.write(accepted.id, 0, b"hi")
            stored = store.finish(accepted.id, final_seq=0)
            await bridge.turns.new_session()
            return stored.path

    path = asyncio.run(scenario())

    assert not path.exists()


def test_the_page_is_told_the_bridges_per_file_attachment_limit(tmp_path: Path) -> None:
    """So a client can refuse a file by name before sending any of it, which
    the bridge's own refusal cannot do: it knows the size, not which of
    several files the user just dropped."""
    with_store = config(
        tmp_path,
        attachment_root=tmp_path / "uploads",
        attachment_limits=AttachmentLimits(max_bytes=4096),
    )

    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(with_store, http, connector=FakeConnector())
            return bridge.server._factory(object())._max_attachment_bytes  # type: ignore[arg-type]

    assert asyncio.run(scenario()) == 4096


def test_a_bridge_with_no_store_tells_the_page_no_limit(tmp_path: Path) -> None:
    async def scenario() -> Any:
        async with httpx.AsyncClient() as http:
            bridge = build_bridge(config(tmp_path), http, connector=FakeConnector())
            return bridge.server._factory(object())._max_attachment_bytes  # type: ignore[arg-type]

    assert asyncio.run(scenario()) is None
