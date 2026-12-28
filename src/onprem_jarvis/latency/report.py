"""Turns logs into a stage table: p50/p90 per stage, and the median turn's path.

Inputs are the JSON log lines the services already write: the bridge's
`bridge.turn.timeline` (one per turn), the phone's `bridge.client.*`
milestones (joined by turn id), the speech service's `speech.*.completed`
diagnostics (joined by time, since the speech service never sees turn ids),
and optionally the turn driver's results file (joined by turn id).

Every stage runs between two consecutive boundaries of one chain, so a turn's
stages add up to its time to first audio (TTFA). See
`docs/plans/completed/plan-turn-latency-part-1.md`.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from onprem_jarvis.protocol import TurnMode

#: The chain of one turn: (stage, boundary it ends at). Absent boundaries are skipped.
CHAIN: Final = (
    ("upload", "audio_received"),
    ("transcribe", "transcribed"),
    ("agent_first_token", "first_delta"),
    ("agent_stream", "reply_final"),
    ("synthesize", "synthesized"),
    ("send", "audio_sent"),
    ("play", "playback_started"),
)
#: Where synthesis time goes, from the speech service's diagnostics (seconds).
SYNTH_PARTS: Final = ("queue_seconds", "render_seconds", "encode_seconds")
_CLIENT_MARKS: Final = {
    "bridge.client.app.recording.stop_tapped": "stop_tapped",
    "bridge.client.player.playback.started": "playback_started",
}
#: Slack when matching a speech log line to a turn's synthesis window.
_JOIN_SLACK_S: Final = 0.25


@dataclass
class TurnRecord:
    """Everything known about one turn. Marks are ms after the bridge saw it begin."""

    turn: str
    mode: str
    outcome: str
    started_at: float
    marks: dict[str, int]
    prompt: str = "?"
    synthesis: dict[str, float] = field(default_factory=dict)
    correlation_id: str = ""
    synthesis_join: str = "missing"

    def at(self, mark: str) -> float:
        """Wall-clock epoch seconds of a mark."""
        return self.started_at + self.marks[mark] / 1000

    def anchor(self) -> str | None:
        """The boundary TTFA starts at: the send tap, else the final chunk, else the begin."""
        if "stop_tapped" in self.marks:
            return "stop_tapped"
        return "audio_received" if self.mode == TurnMode.VOICE else None

    def stages(self) -> dict[str, int]:
        """Each stage's duration in ms, in chain order, from the anchor on."""
        anchor = self.anchor()
        previous = self.marks.get(anchor, 0) if anchor else 0
        # A client anchor (the send tap) precedes the whole chain.
        started = anchor is None or anchor not in {boundary for _, boundary in CHAIN}
        durations: dict[str, int] = {}
        for stage, boundary in CHAIN:
            if boundary not in self.marks:
                continue
            if not started:
                started = boundary == anchor
                continue
            durations[stage] = self.marks[boundary] - previous
            previous = self.marks[boundary]
        return durations

    def headline(self) -> dict[str, int]:
        """TTFA and time to text, in ms from the anchor, where known."""
        anchor = self.anchor()
        start = self.marks.get(anchor, 0) if anchor else 0
        last = "playback_started" if "playback_started" in self.marks else "audio_sent"
        out = {}
        if last in self.marks:
            out["ttfa"] = self.marks[last] - start
        if "reply_final" in self.marks:
            out["time_to_text"] = self.marks["reply_final"] - start
        return out


def parse_lines(lines: Iterable[str]) -> list[dict[str, Any]]:
    """The JSON objects among `lines`; anything else (uvicorn, warnings) is skipped."""
    records = []
    for line in lines:
        start = line.find("{")
        if start < 0:
            continue
        try:
            record = json.loads(line[start:])
        except ValueError:
            continue
        if isinstance(record, dict) and "event" in record and "ts" in record:
            records.append(record)
    return records


def epoch(ts: str) -> float:
    """Epoch seconds of a log `ts` such as `2026-10-15T14:52:37.366Z`."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def build_turns(
    bridge: Sequence[Mapping[str, Any]],
    speech: Sequence[Mapping[str, Any]] = (),
    driver: Sequence[Mapping[str, Any]] = (),
) -> list[TurnRecord]:
    """Join the three sources into one record per timed turn."""
    turns: dict[str, TurnRecord] = {}
    for record in bridge:
        if record["event"] == "bridge.turn.timeline" and (turn := _timeline_turn(record)):
            turns[turn.turn] = turn
    for record in bridge:
        mark = _CLIENT_MARKS.get(record["event"])
        turn = turns.get(record.get("turn") or "")
        if mark and turn is not None:
            turn.marks.setdefault(mark, round((epoch(record["ts"]) - turn.started_at) * 1000))
    labels = {str(r.get("turn")): str(r.get("prompt", "?")) for r in driver}
    syntheses = [r for r in speech if r["event"] == "speech.synthesis.completed"]
    for turn in turns.values():
        turn.prompt = labels.get(turn.turn, turn.prompt)
        turn.synthesis = _synthesis_for(turn, syntheses)
    return sorted(turns.values(), key=lambda t: t.started_at)


def _timeline_turn(record: Mapping[str, Any]) -> TurnRecord | None:
    """One `bridge.turn.timeline` line as a turn; None if a field is missing or mistyped.

    Logs from an older or broken bridge must not stop the whole report.
    """
    turn, mode, outcome = record.get("turn"), record.get("mode"), record.get("outcome")
    started_at = record.get("started_at")
    if not all(isinstance(value, str) for value in (turn, mode, outcome)):
        return None
    if not isinstance(started_at, int | float) or isinstance(started_at, bool):
        return None
    marks = {k[:-3]: int(v) for k, v in record.items() if k.endswith("_ms") and isinstance(v, int)}
    marks.pop("total", None)
    return TurnRecord(
        str(turn),
        str(mode),
        str(outcome),
        float(started_at),
        marks,
        correlation_id=str(record.get("correlation_id", "")),
    )


def _synthesis_for(turn: TurnRecord, syntheses: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    if turn.correlation_id:
        matches = [r for r in syntheses if r.get("correlation_id") == turn.correlation_id]
        return _joined(turn, matches, "identity")
    if "reply_final" not in turn.marks or "synthesized" not in turn.marks:
        return {}
    # Spoken in segments, synthesis completes at the end of the audio, not its start.
    end = "audio_complete" if "audio_complete" in turn.marks else "synthesized"
    low, high = turn.at("reply_final") - _JOIN_SLACK_S, turn.at(end) + _JOIN_SLACK_S
    matches = [
        r for r in syntheses if not r.get("correlation_id") and low <= epoch(r["ts"]) <= high
    ]
    return _joined(turn, matches, "legacy_time")


def _joined(
    turn: TurnRecord, matches: Sequence[Mapping[str, Any]], method: str
) -> dict[str, float]:
    if len(matches) != 1:
        turn.synthesis_join = "ambiguous" if matches else "missing"
        return {}
    turn.synthesis_join = method
    return {k: float(v) for k, v in matches[0].items() if isinstance(v, int | float)}


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile; `p` in (0, 100]."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def stage_rows(turns: Sequence[TurnRecord]) -> list[tuple[str, int, float, float]]:
    """(name, n, p50 ms, p90 ms) for each stage, its synthesis parts, and the headlines."""
    series: dict[str, list[float]] = {}
    for turn in turns:
        for name, ms in turn.stages().items():
            series.setdefault(name, []).append(ms)
            if name == "synthesize":
                for part in SYNTH_PARTS:
                    if part in turn.synthesis:
                        label = f"  synth.{part.removesuffix('_seconds')}"
                        series.setdefault(label, []).append(turn.synthesis[part] * 1000)
        for name, ms in turn.headline().items():
            series.setdefault(name.upper(), []).append(ms)
    return [(n, len(v), percentile(v, 50), percentile(v, 90)) for n, v in series.items()]


def median_turn(turns: Sequence[TurnRecord]) -> TurnRecord | None:
    """The turn whose TTFA is the median (lower median for an even count)."""
    timed = sorted((t for t in turns if "ttfa" in t.headline()), key=lambda t: t.headline()["ttfa"])
    return timed[(len(timed) - 1) // 2] if timed else None


def render(turns: Sequence[TurnRecord], *, width: int = 40) -> str:
    """The full report as Markdown: counts, then a stage table and path per mode."""
    lines = ["# Turn latency report", ""]
    outcomes: dict[str, int] = {}
    for turn in turns:
        outcomes[turn.outcome] = outcomes.get(turn.outcome, 0) + 1
    lines.append(
        f"Turns: {len(turns)}; outcomes: "
        + ", ".join(f"{k} {v}" for k, v in sorted(outcomes.items()))
    )
    runaways = [t for t in turns if t.synthesis.get("capped_units", 0) > 0]
    lines.append(f"Turns with a Qwen runaway (capped units): {len(runaways)}")
    joins: dict[str, int] = {}
    for turn in turns:
        joins[turn.synthesis_join] = joins.get(turn.synthesis_join, 0) + 1
    lines.append("Synthesis joins: " + ", ".join(f"{k} {v}" for k, v in sorted(joins.items())))
    for mode in TurnMode:
        ok = [t for t in turns if t.mode == mode and t.outcome == "ok"]
        if not ok:
            continue
        lines += [
            "",
            f"## {mode} turns (ok: {len(ok)})",
            "",
            "| stage | n | p50 ms | p90 ms |",
            "| --- | --- | --- | --- |",
        ]
        lines += [
            f"| {name} | {n} | {p50:.0f} | {p90:.0f} |" for name, n, p50, p90 in stage_rows(ok)
        ]
        if (median := median_turn(ok)) is not None:
            lines += [
                "",
                f"Critical path of the median turn ({median.turn}, {median.prompt}):",
                "",
                "```",
            ]
            lines += _path(median, width)
            lines.append("```")
    return "\n".join(lines) + "\n"


def _path(turn: TurnRecord, width: int) -> list[str]:
    stages = turn.stages()
    total = sum(stages.values()) or 1
    return [
        f"{name:<18} {ms:>7} ms  {'#' * max(1, round(ms / total * width)) if ms else ''}"
        for name, ms in stages.items()
    ] + [f"{'TTFA':<18} {turn.headline().get('ttfa', 0):>7} ms"]
