"""Audio artifacts for opt-in live TTS checks; never used by fast fake-audio tests."""

from __future__ import annotations

import json
import re
import subprocess
import wave
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from onprem_jarvis.latency.playback import SegmentTiming, analyze_playback

from .tts_pipeline import PipelineResult

RATE = 1.25
SAMPLE_RATE = 24_000
SAMPLE_BYTES = 2
_NATURAL_END = re.compile(r"""[.!?,;:]["'\u201d\u2019)]*$""")


def save_audio_report(result: PipelineResult, directory: Path) -> dict[str, Any]:
    """Save complete Ogg segments and an idealized timed playback WAV.

    Arrival timing includes the scripted agent, speech HTTP request, and bridge
    framing. The WAV simulates supply starvation at 1.25x; browser src-switch
    delays are excluded. Internal encoded silence remains in the decoded PCM.
    """
    directory.mkdir(parents=True, exist_ok=True)
    timings: list[SegmentTiming] = []
    decoded: list[bytes] = []
    for index, (audio, arrival) in enumerate(
        zip(result.segments, result.segment_arrivals, strict=True)
    ):
        path = directory / f"segment-{index:02d}.ogg"
        path.write_bytes(audio)
        timings.append(SegmentTiming(arrival, _duration(path)))
        decoded.append(_decode(path))
    playback = analyze_playback(timings, RATE)
    _write_playout(directory / "playback.wav", decoded, playback.gaps_s)
    report = _report(result, timings, directory)
    report["buffering"] = _buffering_reports(directory, timings, decoded)
    (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def _report(
    result: PipelineResult, timings: list[SegmentTiming], directory: Path
) -> dict[str, Any]:
    playback = analyze_playback(timings, RATE)
    return {
        "turn": result.turn,
        "playback_rate": RATE,
        "segments": [
            {"arrival_s": t.arrival_s, "audio_s": t.audio_s, "caption": caption}
            for t, caption in zip(timings, result.captions, strict=True)
        ],
        "first_audio_s": timings[0].arrival_s if timings else None,
        "supply_gaps_s": playback.gaps_s,
        "max_supply_gap_s": max(playback.gaps_s, default=0.0),
        "required_startup_reserve_s": playback.startup_buffer_s,
        "mid_phrase_boundaries": [
            i for i, caption in enumerate(result.captions[:-1]) if not _NATURAL_END.search(caption)
        ],
        "silences": _silences(directory / "playback.wav") if timings else [],
        "limitations": "Ideal playback; excludes browser loading. Boundary flags are heuristics.",
    }


def assert_audio_quality(report: Mapping[str, Any], limits: Mapping[str, str]) -> None:
    """Apply explicitly requested quality gates after preserving audio artifacts.

    Unset gates leave a measurement-only baseline. Low-energy silence includes
    leading/trailing regions and is not an automatic judgment of natural prosody.
    """
    scenario = limits.get("JARVIS_TTS_PLAYBACK", "immediate")
    if scenario == "immediate":
        playback = report
    elif scenario in report.get("buffering", {}):
        playback = report["buffering"][scenario]
    else:
        raise ValueError(f"Unknown playback comparison: {scenario}")
    metrics = {
        "JARVIS_TTS_MAX_GAP_S": playback["max_supply_gap_s"],
        "JARVIS_TTS_MAX_MID_PHRASE": len(report["mid_phrase_boundaries"]),
        "JARVIS_TTS_MAX_SILENCE_S": max(playback["silences"], default=0.0),
    }
    failures = []
    for setting, measured in metrics.items():
        if setting in limits:
            limit = float(limits[setting])
            if not (limit >= 0 and measured <= limit):
                failures.append(f"{setting}: measured {measured} > {limit}")
    assert not failures, "; ".join(failures)


def _duration(path: Path) -> float:
    output = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(json.loads(output.stdout)["format"]["duration"])


def _decode(path: Path) -> bytes:
    return subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-af",
            f"atempo={RATE}",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-f",
            "s16le",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
    ).stdout


def _write_playout(path: Path, decoded: list[bytes], gaps: tuple[float, ...]) -> None:
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(SAMPLE_BYTES)
        output.setframerate(SAMPLE_RATE)
        for pcm, gap in zip(decoded, gaps, strict=True):
            output.writeframes(b"\0" * (round(gap * SAMPLE_RATE) * SAMPLE_BYTES))
            output.writeframes(pcm)


def _silences(path: Path) -> list[float]:
    output = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(path),
            "-af",
            "silencedetect=noise=-35dB:d=0.2",
            "-f",
            "null",
            "-",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return [float(value) for value in re.findall(r"silence_duration: ([\d.]+)", output.stderr)]


def _buffering_reports(
    directory: Path, timings: list[SegmentTiming], decoded: list[bytes]
) -> dict[str, Any]:
    if not timings:
        return {}
    whole_reply = timings[-1].arrival_s - timings[0].arrival_s
    delays = {
        "reserve_1s": min(1.0, whole_reply),
        "reserve_2s": min(2.0, whole_reply),
        "whole_reply": whole_reply,
    }
    reports = {}
    for name, delay in delays.items():
        playback = analyze_playback(timings, RATE, startup_delay_s=delay)
        path = directory / f"playback-{name}.wav"
        _write_playout(path, decoded, playback.gaps_s)
        reports[name] = {
            "startup_delay_s": delay,
            "first_audio_s": timings[0].arrival_s + delay,
            "max_supply_gap_s": max(playback.gaps_s, default=0.0),
            "completed_s": playback.completed_s,
            "remaining_required_reserve_s": playback.startup_buffer_s,
            "silences": _silences(path),
        }
    return reports
