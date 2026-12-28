"""The `--profile demo` quickstart, run for real and driven through one turn.

This is the automated half of slice 5's exit test, "a fresh VM with only
Docker and Tailscale reaches a spoken reply in <= 10 min, timed". It starts
the real containers, waits for the bridge, opens the same WebSocket the
browser opens, streams an Ogg clip at it and insists a transcript, a reply and
played-back audio come back. The two parts it cannot stand in for are the
Tailscale step and a real microphone and speaker, which `README.md` lists as
the manual checks.

It is skipped unless `JARVIS_DEMO_IT=1` is set, because it needs a Docker
daemon, writes images and takes minutes:

    JARVIS_DEMO_IT=1 .venv/bin/python -m pytest tests/integration -q

It never touches an existing deployment: its own Compose project name, its own
ports and `down --volumes` at the end.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Final

import pytest
import websockets
from websockets.typing import Origin

from onprem_jarvis.latency.driver import Prompt, TurnResult, open_session, run_turn

REPO_ROOT: Final = Path(__file__).resolve().parents[2]
#: Its own project, so the developer's running bridge and its state volume are
#: untouched, and `down --volumes` cannot remove theirs.
PROJECT: Final = "onprem-jarvis-demo-it"
#: Ports chosen to miss the documented 8080/8090, which may be in use.
BRIDGE_PORT: Final = 18080
STUB_PORT: Final = 18090
LOGIN: Final = "demo@example.invalid"
#: What the stub transcribes every upload to; it is the bridge's input, and
#: the echo agent's reply, so seeing it proves the whole chain.
STUB_TRANSCRIPT: Final = "This is the stub speech service."
#: The plan's budget for the whole quickstart. `up --build` is the part this
#: test can time; cloning and `tailscale serve` are the rest of it.
BUILD_BUDGET_S: Final = 600.0
READY_TIMEOUT_S: Final = 120.0
#: Overrides the shipped `.env` would otherwise supply. `environment:` beats
#: `env_file:`, so a developer's own `.env` cannot leak into this run.
OVERRIDE: Final = f"""\
services:
  bridge:
    image: onprem-jarvis-bridge:demo-it
    environment:
      AGENT_BACKEND: echo
      BRIDGE_PORT: "{BRIDGE_PORT}"
      # This test stands in for `tailscale serve`: it connects over loopback
      # and sets the identity header itself, exactly as the trusted front end
      # would. Saying so here keeps what the test exercises the same as what
      # `.env.example` ships, rather than a weaker posture only tests use.
      BRIDGE_TRUST_PROXY: tailscale
      BRIDGE_ALLOWED_USERS: {LOGIN}
      BRIDGE_ALLOWED_ORIGINS: ""
      BRIDGE_FILE_ROOTS: ""
      BRIDGE_VAULT_ROOT: ""
      SPEECH_API_TOKEN: ""
      # The stub answers this project's own speech contract, so the demo is
      # `jarvis` mode on loopback, not an OpenAI-compatible server.
      SPEECH_CLIENT: jarvis
      STT_URL: http://127.0.0.1:{STUB_PORT}/v1/audio/transcriptions
      TTS_URL: http://127.0.0.1:{STUB_PORT}/v1/audio/speech
    restart: "no"
  speech-stub:
    image: onprem-jarvis-bridge:demo-it
    restart: "no"
"""

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(
        os.environ.get("JARVIS_DEMO_IT") != "1",
        reason="set JARVIS_DEMO_IT=1 to run the demo profile for real",
    ),
    pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed"),
]


def _compose(override: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one `docker compose` command against the demo stack."""
    command = [
        "docker",
        "compose",
        "--project-name",
        PROJECT,
        "--file",
        str(REPO_ROOT / "compose.yaml"),
        "--file",
        str(override),
        "--profile",
        "demo",
        *args,
    ]
    return subprocess.run(
        command,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=BUILD_BUDGET_S + READY_TIMEOUT_S,
        env={**os.environ, "STUB_SPEECH_PORT": str(STUB_PORT)},
    )


def _wait_for(url: str, deadline: float) -> bool:
    """Poll `url` until it answers 200 or `deadline` passes."""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as answer:
                if answer.status == 200:
                    return True
        except (urllib.error.URLError, OSError, TimeoutError):
            time.sleep(1.0)
    return False


@pytest.fixture(scope="module")
def demo_stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[float]:
    """Bring the demo profile up, yield how long that took, tear it down."""
    override = tmp_path_factory.mktemp("compose") / "demo-it.yaml"
    override.write_text(OVERRIDE, encoding="utf-8")
    started = time.monotonic()
    up = _compose(override, "up", "--detach", "--build")
    assert up.returncode == 0, f"compose up failed:\n{up.stdout}\n{up.stderr}"
    try:
        # The clock starts when `up` returns, not when it began. It used to be
        # `started + BUILD_BUDGET_S + READY_TIMEOUT_S`, which spent the whole
        # build budget waiting on a bridge that was already up: the stranger
        # test on 2026-12-10 sat silent for twelve minutes before failing.
        # The build is timed by the budget test; this is readiness alone.
        ready = _wait_for(
            f"http://127.0.0.1:{BRIDGE_PORT}/healthz", time.monotonic() + READY_TIMEOUT_S
        )
        logs = _compose(override, "logs", "--no-color", "--tail", "60").stdout
        assert ready, (
            f"the bridge never answered http://127.0.0.1:{BRIDGE_PORT}/healthz within "
            f"{READY_TIMEOUT_S:.0f}s of `up` returning. Read the log below before blaming "
            f"the bridge: if it logged `bridge.server.listening` and the container reported "
            f"healthy, then it started correctly and the port is simply not reachable from "
            f"here. Every service uses `network_mode: host`, which on Docker Desktop is the "
            f"loopback of Docker's own Linux VM rather than this machine's, so nothing on "
            f"the host can connect. "
            f"See docs/onprem-jarvis/findings-stranger-test-2026-12-10.md, stuck point 2."
            f"\n{logs}"
        )
        yield time.monotonic() - started
    finally:
        _compose(override, "down", "--volumes", "--remove-orphans")


def test_demo_profile_comes_up_within_the_quickstart_budget(demo_stack: float) -> None:
    assert demo_stack < BUILD_BUDGET_S, (
        f"the demo profile took {demo_stack:.0f}s to build and answer /healthz, over the "
        f"{BUILD_BUDGET_S:.0f}s the README promises."
    )


def test_demo_profile_serves_the_browser_client(demo_stack: float) -> None:
    with urllib.request.urlopen(f"http://127.0.0.1:{BRIDGE_PORT}/", timeout=5) as answer:
        body = answer.read().decode("utf-8", "replace")

    assert answer.status == 200
    assert "<html" in body.lower()


def test_demo_profile_answers_a_voice_turn_with_transcript_and_audio(demo_stack: float) -> None:
    clip = (REPO_ROOT / "deploy" / "bridge" / "stub_reply.ogg").read_bytes()

    result = asyncio.run(_one_voice_turn(clip))

    assert result.outcome == "ok", f"the turn failed: {result.to_json()}"
    assert "transcript" in result.marks, "no transcript frame: speech-to-text did not answer"
    # The echo agent says back what the stub transcribed, so a reply at least
    # that long means the agent saw the transcript, not an empty turn.
    assert result.reply_chars >= len(STUB_TRANSCRIPT), f"reply too short: {result.to_json()}"
    assert result.audio_bytes > 0, "no audio frames: nothing would have been spoken"
    assert "idle" in result.marks, "the bridge never finished the turn"


async def _one_voice_turn(clip: bytes) -> TurnResult:
    """Open `/ws` as the page does and play one recorded question through it."""
    host = f"127.0.0.1:{BRIDGE_PORT}"
    async with websockets.connect(
        f"ws://{host}/ws",
        origin=Origin(f"http://{host}"),
        additional_headers={"Tailscale-User-Login": LOGIN},
        max_size=None,
    ) as connection:
        await open_session(connection)
        return await run_turn(
            connection,
            turn="demo-it-1",
            prompt=Prompt("demo", "unused for a voice turn"),
            clip=clip,
        )
