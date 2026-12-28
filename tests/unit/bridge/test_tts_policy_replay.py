"""Replay measured GPU policy output through the real agent/bridge wire path.

Set JARVIS_TTS_COMPARISON to a manifest from render-tts-comparison.py. Virtual
arrival times preserve measured generation timing without sleeps or another GPU.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.segments import END_RECORD, frame_segment

from .tts_audio import assert_audio_quality, save_audio_report
from .tts_pipeline import run_pipeline

MANIFEST = os.getenv("JARVIS_TTS_COMPARISON", "")
RECORDS = json.loads(Path(MANIFEST).read_text())["records"] if MANIFEST else []


class _Clock:
    at = 0.0

    def __call__(self) -> float:
        return self.at


class _MeasuredAudio(httpx.AsyncByteStream):
    def __init__(self, segments: list[dict[str, Any]], clock: _Clock) -> None:
        self.segments, self.clock = segments, clock

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for segment in self.segments:
            self.clock.at = segment["arrival_s"]
            yield frame_segment(Segment(Path(segment["file"]).read_bytes(), segment["text"]))
        yield END_RECORD


@pytest.mark.parametrize(
    "record", RECORDS, ids=[f"{r['repeat']}-{r['case']}-{r['policy']}" for r in RECORDS]
)
def test_measured_policy_audio_survives_agent_to_browser_pipeline(
    record: dict[str, Any], tmp_path: Path
) -> None:
    async def scenario() -> None:
        clock = _Clock()
        stream = _MeasuredAudio(record["segments"], clock)
        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
        async with httpx.AsyncClient(transport=transport) as http:
            result = await run_pipeline(http, record["text"], clock=clock)
        assert result.segment_arrivals == [s["arrival_s"] for s in record["segments"]]
        assert not result.errors
        assert result.final_text == record["text"]
        assert " ".join(result.captions) == record["spoken"]
        result.assert_wire_contract()
        root = Path(os.getenv("JARVIS_TTS_ARTIFACTS", str(tmp_path)))
        case = f"{record['repeat']}-{record['case']}-{record['policy']}"
        report = save_audio_report(result, root / case)
        report["model_diagnostics"] = record["diagnostics"]
        report["transcripts"] = record["transcripts"]
        (root / case / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        assert_audio_quality(report, os.environ)

    asyncio.run(scenario())
