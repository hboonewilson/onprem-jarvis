"""Opt-in real voice model through scripted agent -> bridge -> browser frames.

JARVIS_TTS_URL opts into the already-running service. No LLM or extra GPU model
is loaded. Each case saves listening artifacts under JARVIS_TTS_ARTIFACTS.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from onprem_jarvis.core.env import parse_env_file

from .tts_audio import assert_audio_quality, save_audio_report
from .tts_pipeline import PipelineResult, run_pipeline

ROOT = Path(__file__).parents[3]
CASES = [
    case
    for name in ("tts_conversation.json", "tts_continuity_timing.json")
    for case in json.loads((ROOT / "tests/fixtures" / name).read_text())
]
pytestmark = [
    pytest.mark.live_tts,
    pytest.mark.skipif(not os.getenv("JARVIS_TTS_URL"), reason="Set JARVIS_TTS_URL for real TTS"),
]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_live_tts_scripted_conversation_reaches_browser_with_measured_audio(
    case: dict[str, str], tmp_path: Path
) -> None:
    env = {
        **parse_env_file(ROOT / "deploy/bridge/.env"),
        **parse_env_file(ROOT / ".env"),
        **os.environ,
    }

    async def scenario() -> PipelineResult:
        async with httpx.AsyncClient() as http:
            return await run_pipeline(
                http,
                case["text"],
                url=env["JARVIS_TTS_URL"],
                token=env.get("SPEECH_API_TOKEN", ""),
                turn=f"tts-{case['name']}-{uuid4().hex[:12]}",
            )

    result = asyncio.run(scenario())
    directory = Path(env.get("JARVIS_TTS_ARTIFACTS", str(tmp_path))) / case["name"]
    report = save_audio_report(result, directory)
    assert result.final_text == case["text"]
    assert not result.errors
    assert " ".join(result.captions) == case["spoken"]
    if case["spoken"]:
        result.assert_wire_contract()
        assert all(s["audio_s"] > 0 for s in report["segments"])
    else:
        assert not result.segments
    assert_audio_quality(report, env)
