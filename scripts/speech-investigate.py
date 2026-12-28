#!/usr/bin/env python3
"""Measure fixed TTS cases with request IDs and simulated playback supply gaps.

Uses the running speech service, never loads models or restarts services.
Credentials are read from existing env files/environment, never copied to output.
Audio timing is captured before ffprobe runs. Example:

    .venv/bin/python scripts/speech-investigate.py --repeat 3 --out runs/speech-probe
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import subprocess
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from onprem_jarvis.bridge.speech_client import SpeechClient
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.core.correlation import (
    CORRELATION_HEADER,
    REQUEST_HEADER,
    correlation_scope,
    new_id,
)
from onprem_jarvis.core.env import parse_env_file
from onprem_jarvis.core.observability import configure
from onprem_jarvis.latency.playback import SegmentTiming, analyze_playback

ROOT = Path(__file__).resolve().parents[1]


class ProbeCase(BaseModel):
    """Validated fixed-text case, kept out of diagnostic output."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, pattern=r"^[a-z_]+$")
    text: str = Field(min_length=1)


def audio_duration(path: Path) -> float:
    """Read saved Ogg duration after all arrival timestamps have been recorded."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout)


class Probe:
    """Run service cases with immutable per-call context and response identity checks."""

    def __init__(self, args: argparse.Namespace, token: str) -> None:
        self.args = args
        self.responses: dict[str, list[dict[str, str]]] = {}
        self.http = httpx.AsyncClient(event_hooks={"response": [self.record_response]})
        self.speech = SpeechClient(
            SpeechHttp(self.http, client_name="speech-investigate", api_token=token),
            stt_url=args.url + "/v1/audio/transcriptions",
            tts_url=args.url + "/v1/audio/speech",
            voice="Aiden",
        )

    async def record_response(self, response: httpx.Response) -> None:
        """Check echoed request identity without retaining authentication headers."""
        sent = response.request.headers
        cid, rid = sent[CORRELATION_HEADER], sent[REQUEST_HEADER]
        if response.headers.get(REQUEST_HEADER) != rid:
            raise RuntimeError("Speech response request ID does not match; deploy tracing first.")
        if response.headers.get(CORRELATION_HEADER) != cid:
            raise RuntimeError("Speech response correlation ID does not match.")
        self.responses.setdefault(cid, []).append(
            {
                "request_id": rid,
                "traceparent": sent.get("traceparent", ""),
                "status": str(response.status_code),
            }
        )

    async def run(self, case: ProbeCase, repeat: int, cancel: bool = False) -> dict[str, Any]:
        """Capture an entire response, or deliberately close after its first segment."""
        cid = new_id()
        started_at = datetime.now(UTC).isoformat()
        start = time.monotonic()
        pieces: list[tuple[float, str, bytes]] = []
        with correlation_scope(cid):
            async with contextlib.aclosing(self.speech.synthesize_segments(case.text)) as stream:
                async for segment in stream:
                    pieces.append((time.monotonic() - start, segment.text, segment.audio))
                    if cancel:
                        break
        response_end = time.monotonic() - start
        segments = self.save_segments(cid, pieces)
        playback = analyze_playback(
            [SegmentTiming(s["arrival_s"], s["audio_s"]) for s in segments], self.args.rate
        )
        return {
            "case": case.name,
            "repeat": repeat,
            "correlation_id": cid,
            "requests": self.responses.pop(cid),
            "started_at": started_at,
            "cancelled_after_first": cancel,
            "response_end_s": response_end,
            "segments": segments,
            "playback": asdict(playback),
        }

    def save_segments(
        self, cid: str, pieces: list[tuple[float, str, bytes]]
    ) -> list[dict[str, Any]]:
        """Save audio and measure durations; do not write synthesized text to logs."""
        segments = []
        for index, (arrival, text, audio) in enumerate(pieces):
            path = self.args.out / f"{cid}-{index}.ogg"
            path.write_bytes(audio)
            segments.append(
                {
                    "segment": index,
                    "arrival_s": arrival,
                    "audio_s": audio_duration(path),
                    "chars": len(text),
                }
            )
        return segments


async def drive(args: argparse.Namespace) -> None:
    """Run bounded sequential or overlapping probes, writing metadata as each completes."""
    env = {
        **parse_env_file(ROOT / "deploy/bridge/.env"),
        **parse_env_file(ROOT / ".env"),
        **os.environ,
    }
    cases = TypeAdapter(list[ProbeCase]).validate_json(args.fixtures.read_text())
    if args.cases:
        selected = set(args.cases)
        if selected - {case.name for case in cases}:
            raise ValueError("Unknown probe case; use names from the fixture file.")
        cases = [case for case in cases if case.name in selected]
    args.out.mkdir(parents=True, exist_ok=True)
    probe = Probe(args, env.get("SPEECH_API_TOKEN", ""))
    semaphore = asyncio.Semaphore(args.concurrency)
    with (args.out / "results.jsonl").open("a", encoding="utf-8") as output:

        async def run(case: ProbeCase, repeat: int) -> None:
            async with semaphore:
                result = await probe.run(case, repeat, args.cancel_after_first)
                output.write(json.dumps(result) + "\n")
                output.flush()
                print(json.dumps(result), flush=True)

        try:
            await asyncio.gather(*(run(c, r) for r in range(args.repeat) for c in cases))
            if args.cancel_after_first:
                successor = await probe.run(ProbeCase(name="after_cancel", text="Hello there."), 0)
                output.write(json.dumps(successor) + "\n")
                print(json.dumps(successor), flush=True)
        finally:
            await probe.http.aclose()


def main() -> None:
    """Parse the probe configuration and initialize the existing observability stack."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://127.0.0.1:8090")
    parser.add_argument(
        "--fixtures", type=Path, default=ROOT / "tests/fixtures/speech_constraints.json"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--concurrency", type=int, choices=[1, 2], default=1)
    parser.add_argument("--rate", type=float, default=1.25)
    parser.add_argument("--cancel-after-first", action="store_true")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    analyze_playback([], args.rate)
    configure("onprem_jarvis.speech-investigate")
    asyncio.run(drive(args))


if __name__ == "__main__":
    main()
