#!/usr/bin/env python3
"""Play fixed voice and text turns through the real bridge, without the phone.

Step 1 of docs/plans/completed/plan-turn-latency-part-1.md. Connects over the
tailnet exactly as the phone does (same URL, same Origin, Tailscale identity),
plays every prompt in onprem_jarvis.latency.driver.PROMPTS as a text turn and as a
voice turn, repeats the set, and writes one JSON line per turn. Then:

    .venv/bin/python scripts/turn-driver.py --repeat 7 --out runs/latency.jsonl
    .venv/bin/python scripts/turn-report.py --driver runs/latency.jsonl

The voice clips are the prompts spoken by the speech service once, cached in
~/.cache/onprem-jarvis/turn-driver/. Generating them uses the GPU, so it happens
before the first timed turn.

Turns go to the real agent session (agent:main:voice): they cost tokens and
add to that session's history. Mode and prompt order alternate each repeat,
so context growth during a run does not favour one kind of turn.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import websockets

from onprem_jarvis.latency.driver import PROMPTS, Prompt, open_session, run_turn

DEFAULT_URL = "wss://gpu-host.your-tailnet.ts.net/ws"
DEFAULT_TTS_URL = "http://127.0.0.1:8090/v1/audio/speech"
CLIP_DIR = Path.home() / ".cache" / "onprem-jarvis" / "turn-driver"


def clip_for(prompt: Prompt, tts_url: str) -> bytes:
    """The prompt as spoken audio, rendered once and cached by its text."""
    path = CLIP_DIR / f"{hashlib.sha256(prompt.text.encode()).hexdigest()[:16]}.ogg"
    if not path.is_file():
        print(f"rendering voice clip for '{prompt.label}'…", file=sys.stderr)
        response = httpx.post(tts_url, json={"text": prompt.text}, timeout=180)
        response.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
    return path.read_bytes()


def plan(repeat: int, modes: list[str]) -> list[tuple[str, Prompt]]:
    """Every (mode, prompt) once per repeat, with the order flipped on odd repeats."""
    turns = []
    for index in range(repeat):
        round_ = [(mode, prompt) for prompt in PROMPTS for mode in modes]
        turns += round_[::-1] if index % 2 else round_
    return turns


async def drive(args: argparse.Namespace) -> int:
    clips = {p.label: clip_for(p, args.tts_url) for p in PROMPTS} if "voice" in args.modes else {}
    origin = "https://" + urlsplit(args.url).netloc
    args.out.parent.mkdir(parents=True, exist_ok=True)
    failures = 0
    async with websockets.connect(args.url, origin=origin, max_size=None) as connection:
        await open_session(connection)
        with args.out.open("a", encoding="utf-8") as out:
            for number, (mode, prompt) in enumerate(plan(args.repeat, args.modes), start=1):
                turn = f"drv-{uuid.uuid4().hex[:12]}"
                clip = clips[prompt.label] if mode == "voice" else None
                result = await run_turn(connection, turn=turn, prompt=prompt, clip=clip)
                out.write(result.to_json() + "\n")
                out.flush()
                failures += result.outcome != "ok"
                last = result.marks.get("last_audio", result.marks.get("idle", 0))
                print(f"{number:>3} {mode:<5} {prompt.label:<6} {result.outcome:<12} {last:>6} ms")
                await asyncio.sleep(args.gap)
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default=DEFAULT_URL, help="the bridge's WebSocket URL")
    parser.add_argument("--tts-url", default=DEFAULT_TTS_URL, help="for rendering voice clips")
    parser.add_argument("--repeat", type=int, default=4, help="how many times to play the set")
    parser.add_argument("--modes", nargs="+", choices=["voice", "text"], default=["voice", "text"])
    parser.add_argument("--gap", type=float, default=2.0, help="seconds between turns")
    parser.add_argument("--out", type=Path, default=Path(f"runs/latency-{int(time.time())}.jsonl"))
    args = parser.parse_args()
    print(f"results -> {args.out}", file=sys.stderr)
    return asyncio.run(drive(args))


if __name__ == "__main__":
    sys.exit(main())
