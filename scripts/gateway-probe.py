#!/usr/bin/env python3
"""Slice 2's exit test: prove the bridge's gateway client works against the real thing.

Everything in `onprem_jarvis.bridge.gateway_*` was written against a reading of the
OpenClaw source and tested against a fake. This script is the first contact
with a live gateway. Run it on the host that runs the gateway
before trusting slice 2.

It connects, prints what the gateway says it supports, sends one prompt, and
streams the reply back event by event with timings. Exit status is the result:
0 means slice 2 passes.

    python3 scripts/gateway-probe.py --env .env
    python3 scripts/gateway-probe.py --prompt "Reply with the single word: pong."
    python3 scripts/gateway-probe.py --abort-after 2   # also exercise chat.abort

Reads OPENCLAW_GATEWAY_URL, OPENCLAW_GATEWAY_TOKEN and OPENCLAW_SESSION_KEY
from the env file, with real environment variables taking precedence. The token
is never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

from onprem_jarvis.bridge.exceptions import GatewayError
from onprem_jarvis.bridge.gateway_client import GatewayClient
from onprem_jarvis.bridge.gateway_frames import REQUIRED_EVENTS, REQUIRED_METHODS
from onprem_jarvis.bridge.gateway_runs import (
    ReplyDelta,
    ReplyFinal,
    RunAborted,
    RunFailed,
    ToolActivity,
)
from onprem_jarvis.bridge.gateway_transport import connect_websocket
from onprem_jarvis.core.env import parse_env_file
from onprem_jarvis.core.exceptions import OperationTimeoutError

DEFAULT_PROMPT = "Reply with exactly: pong. Then stop."


def _default_env_file() -> Path:
    """The env file this host's bridge actually loads.

    `compose.yaml` lists the root `.env` and then `deploy/bridge/.env`, so the
    second wins a key set in both. Resolve the same way: the legacy file if
    this host has one, otherwise the root file a new install creates. The
    default used to be the legacy path alone, which is absent on a quickstart
    install.

    Returns:
        The env file to read when `--env` is not given.
    """
    legacy = Path("deploy/bridge/.env")
    return legacy if legacy.is_file() else Path(".env")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, default=_default_env_file())
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--session", help="Overrides OPENCLAW_SESSION_KEY.")
    parser.add_argument(
        "--abort-after",
        type=int,
        metavar="N",
        help="Send chat.abort after N reply events, to test the abort path.",
    )
    return parser.parse_args()


def _settings(args: argparse.Namespace) -> tuple[str, str, str]:
    env = {**parse_env_file(args.env), **os.environ}
    missing = [
        k for k in ("OPENCLAW_GATEWAY_URL", "OPENCLAW_GATEWAY_TOKEN") if not env.get(k, "").strip()
    ]
    session = args.session or env.get("OPENCLAW_SESSION_KEY", "").strip()
    if not session:
        missing.append("OPENCLAW_SESSION_KEY")
    if missing:
        sys.exit(
            f"Missing {', '.join(missing)}. Set them in {args.env} or the environment. "
            f"See .env.example at the repository root."
        )
    url = env["OPENCLAW_GATEWAY_URL"].strip()
    if url.startswith("http"):
        url = "ws" + url[4:]
    return url, env["OPENCLAW_GATEWAY_TOKEN"].strip(), session


async def _probe(args: argparse.Namespace) -> int:
    url, token, session = _settings(args)
    client = GatewayClient(connect_websocket, url=url, token=token, version="probe")

    print(f"-> connecting to {url}")
    try:
        hello = await client.connect()
    except (GatewayError, OperationTimeoutError) as error:
        print(f"FAIL  connect: {type(error).__name__}: {error}")
        return 1

    print(
        f"   server {hello.server.version}  protocol {hello.protocol}  conn {hello.server.conn_id}"
    )
    print(f"   tick interval {hello.policy.tick_interval_ms} ms")

    # The handshake already asserts these, but printing them is the point of the
    # probe: it shows which primitive is missing when a future version drops one.
    for label, required, offered in (
        ("method", REQUIRED_METHODS, hello.features.methods),
        ("event", REQUIRED_EVENTS, hello.features.events),
    ):
        for name in required:
            print(f"   {'ok  ' if name in offered else 'MISS'} {label} {name}")

    print("-> health")
    print(f"   {'ok' if await client.health() else 'FAIL'}")

    print(f"-> chat.send to {session}")
    print(f"   prompt: {args.prompt!r}")
    started = time.monotonic()
    deltas = 0
    tools = 0
    final: str | None = None
    try:
        async for event in client.send(session, args.prompt):
            elapsed = time.monotonic() - started
            match event:
                case ReplyDelta(text=text):
                    deltas += 1
                    print(f"   {elapsed:6.2f}s delta  {text!r}")
                case ToolActivity():
                    tools += 1
                    print(f"   {elapsed:6.2f}s tool   {event}")
                case ReplyFinal(text=text):
                    final = text
                    print(f"   {elapsed:6.2f}s final  {text!r}")
                case RunAborted():
                    print(f"   {elapsed:6.2f}s aborted")
                case RunFailed(kind=kind):
                    print(f"   {elapsed:6.2f}s FAILED {kind}")
            if args.abort_after is not None and deltas == args.abort_after:
                print(f"   {elapsed:6.2f}s -> chat.abort")
                await client.abort(session)
    except (GatewayError, OperationTimeoutError) as error:
        print(f"FAIL  send: {type(error).__name__}: {error}")
        await client.close()
        return 1

    await client.close()
    print()
    print(f"   {deltas} delta(s), {tools} tool event(s), final {'yes' if final else 'NO'}")
    if final is None and args.abort_after is None:
        print("FAIL  the run produced no reply.final")
        return 1
    if tools == 0:
        print("note  no tool events: expected unless the prompt made the agent use a tool.")
        print("      To check tool-events really works, try --prompt 'List the files in your")
        print("      working directory.' If tools still never appear, see CLIENT_CAPS in")
        print("      gateway_frames.py -- a missing cap fails silently.")
    print("PASS  slice 2: the gateway client works against the real gateway.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_probe(_parse_args())))
