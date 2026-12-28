"""The latency report: joins the logs per turn and adds up the chain."""

from __future__ import annotations

import json
from typing import Any

import pytest

from onprem_jarvis.core.exceptions import JarvisError
from onprem_jarvis.latency.exceptions import DriverError, PlaybackTimingError
from onprem_jarvis.latency.report import (
    TurnRecord,
    build_turns,
    epoch,
    median_turn,
    parse_lines,
    percentile,
    render,
    stage_rows,
)

START = 1_790_000_000.0  # 2026-09-21T14:13:20Z


def ts(seconds_after_start: float) -> str:
    from datetime import UTC, datetime

    moment = datetime.fromtimestamp(START + seconds_after_start, UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def timeline(
    turn: str = "t-1", mode: str = "text", outcome: str = "ok", **marks: int
) -> dict[str, Any]:
    fields = {f"{k}_ms": v for k, v in marks.items()}
    return {
        "ts": ts(10),
        "event": "bridge.turn.timeline",
        "turn": turn,
        "mode": mode,
        "outcome": outcome,
        "started_at": START,
        "total_ms": 9999,
        **fields,
    }


TEXT = {
    "agent_sent": 5,
    "first_delta": 1000,
    "reply_final": 2000,
    "synthesized": 6000,
    "audio_sent": 6050,
}


def test_parse_lines_keeps_json_records_and_skips_the_rest() -> None:
    lines = [
        'INFO:     127.0.0.1 - "GET /ready HTTP/1.1" 200 OK',
        json.dumps({"ts": ts(0), "event": "a"}),
        "prefix " + json.dumps({"ts": ts(0), "event": "b"}),
        "{not json",
        json.dumps({"no": "event"}),
    ]

    assert [r["event"] for r in parse_lines(lines)] == ["a", "b"]


def test_epoch_reads_log_timestamps() -> None:
    assert epoch(ts(1.5)) == pytest.approx(START + 1.5)


def test_text_turn_stages_run_from_the_begin_and_add_up_to_ttfa() -> None:
    [turn] = build_turns([timeline(**TEXT)])

    assert turn.stages() == {
        "agent_first_token": 1000,
        "agent_stream": 1000,
        "synthesize": 4000,
        "send": 50,
    }
    assert turn.headline() == {"ttfa": 6050, "time_to_text": 2000}


def test_driver_voice_turn_starts_at_the_final_chunk() -> None:
    marks = {"audio_received": 3000, "transcribed": 3300, **{k: v + 3300 for k, v in TEXT.items()}}
    [turn] = build_turns([timeline(mode="voice", **marks)])

    stages = turn.stages()
    assert "upload" not in stages
    assert stages["transcribe"] == 300
    assert sum(stages.values()) == turn.headline()["ttfa"] == 6350


def test_phone_turn_runs_from_the_send_tap_to_playback() -> None:
    marks = {"audio_received": 3000, "transcribed": 3300, **{k: v + 3300 for k, v in TEXT.items()}}
    client = [
        {"ts": ts(2.9), "event": "bridge.client.app.recording.stop_tapped", "turn": "t-1"},
        {"ts": ts(9.6), "event": "bridge.client.player.playback.started", "turn": "t-1"},
        {"ts": ts(9.7), "event": "bridge.client.player.playback.started", "turn": "t-9"},
    ]
    [turn] = build_turns([timeline(mode="voice", **marks), *client])

    stages = turn.stages()
    assert stages["upload"] == 100
    assert stages["play"] == 9600 - 9350
    assert sum(stages.values()) == turn.headline()["ttfa"] == 9600 - 2900


def test_synthesis_diagnostics_join_by_time_window() -> None:
    inside = {
        "ts": ts(5.9),
        "event": "speech.synthesis.completed",
        "queue_seconds": 0.01,
        "render_seconds": 3.5,
        "encode_seconds": 0.2,
        "capped_units": 1,
        "voice": "Aiden",
    }
    outside = {**inside, "ts": ts(30), "render_seconds": 99}
    other = {**inside, "event": "speech.transcription.completed"}

    [turn] = build_turns([timeline(**TEXT)], speech=[other, outside, inside])

    assert turn.synthesis["render_seconds"] == 3.5
    assert "voice" not in turn.synthesis


def test_segmented_synthesis_joins_up_to_the_end_of_the_audio() -> None:
    # Spoken in segments, the speech service logs completion after the last one.
    done = {"ts": ts(8.5), "event": "speech.synthesis.completed", "render_seconds": 6.0}

    [turn] = build_turns([timeline(**TEXT, audio_complete=8600)], speech=[done])

    assert turn.synthesis["render_seconds"] == 6.0


def test_correlated_turn_joins_identity_despite_overlap_and_clock_skew() -> None:
    first = {**timeline("t-1", **TEXT), "correlation_id": "a" * 32}
    second = {**timeline("t-2", **TEXT), "correlation_id": "b" * 32}
    speech = [
        {
            "event": "speech.synthesis.completed",
            "ts": ts(5),
            "correlation_id": "b" * 32,
            "request_id": "c" * 32,
            "render_seconds": 9.0,
        },
        {
            "event": "speech.synthesis.completed",
            "ts": ts(500),
            "correlation_id": "a" * 32,
            "request_id": "d" * 32,
            "render_seconds": 2.0,
        },
    ]
    turns = build_turns([first, second], speech)
    assert [t.synthesis["render_seconds"] for t in turns] == [2.0, 9.0]
    assert [t.synthesis_join for t in turns] == ["identity", "identity"]


def test_correlated_turn_never_falls_back_to_another_requests_timestamp() -> None:
    modern = {**timeline(**TEXT), "correlation_id": "a" * 32}
    other = {"event": "speech.synthesis.completed", "ts": ts(5), "render_seconds": 99.0}
    [turn] = build_turns([modern], [other])
    assert turn.synthesis == {}
    assert turn.synthesis_join == "missing"


def test_legacy_join_is_labelled_and_ambiguous_matches_are_rejected() -> None:
    record = {"event": "speech.synthesis.completed", "ts": ts(5), "render_seconds": 2.0}
    [legacy] = build_turns([timeline(**TEXT)], [record])
    [ambiguous] = build_turns([timeline(**TEXT)], [record, {**record, "ts": ts(5.1)}])
    assert legacy.synthesis_join == "legacy_time"
    assert ambiguous.synthesis == {}
    assert ambiguous.synthesis_join == "ambiguous"


def test_a_turn_without_synthesis_gets_no_diagnostics() -> None:
    [turn] = build_turns(
        [timeline(outcome="tts_failed", agent_sent=5, reply_final=2000)], speech=[]
    )
    assert turn.synthesis == {}


def test_driver_results_label_turns() -> None:
    [turn] = build_turns([timeline(**TEXT)], driver=[{"turn": "t-1", "prompt": "long"}])
    assert turn.prompt == "long"


def test_percentile_is_nearest_rank() -> None:
    values = [float(v) for v in range(1, 11)]
    assert percentile(values, 50) == 5
    assert percentile(values, 90) == 9
    assert percentile([7.0], 90) == 7


def turns_with_ttfa(*ttfas: int) -> list[TurnRecord]:
    return [
        TurnRecord(f"t-{i}", "text", "ok", START, {**TEXT, "audio_sent": ttfa})
        for i, ttfa in enumerate(ttfas)
    ]


def test_median_turn_is_the_lower_median_by_ttfa() -> None:
    median = median_turn(turns_with_ttfa(9000, 7000, 8000, 10000))
    assert median is not None
    assert median.turn == "t-2"
    assert median_turn([]) is None


def test_stage_rows_include_synthesis_parts_and_headlines() -> None:
    [turn] = turns_with_ttfa(6050)
    turn.synthesis = {"queue_seconds": 0.02, "render_seconds": 3.5}

    rows = {name: (n, p50) for name, n, p50, _ in stage_rows([turn])}

    assert rows["  synth.queue"] == (1, 20)
    assert rows["  synth.render"] == (1, 3500)
    assert "  synth.encode" not in rows
    assert rows["TTFA"] == (1, 6050)


def test_render_reports_counts_tables_and_the_median_path() -> None:
    turns = turns_with_ttfa(6050, 7000)
    turns.append(TurnRecord("t-x", "text", "agent_failed", START, {}))
    turns[0].synthesis = {"capped_units": 1.0}

    report = render(turns)

    assert "Turns: 3; outcomes: agent_failed 1, ok 2" in report
    assert "Turns with a Qwen runaway (capped units): 1" in report
    assert "## text turns (ok: 2)" in report
    assert "## voice" not in report
    assert "| synthesize | 2 | 4000 | 4000 |" in report
    assert "Critical path of the median turn (t-0, ?)" in report


@pytest.mark.parametrize(
    "broken",
    [
        {k: v for k, v in timeline(turn="t-2").items() if k != "mode"},
        {**timeline(turn="t-2"), "turn": 7},
        {**timeline(turn="t-2"), "started_at": "yesterday"},
    ],
    ids=["missing-mode", "numeric-turn", "text-start"],
)
def test_a_malformed_timeline_line_is_skipped_not_fatal(broken: dict[str, Any]) -> None:
    turns = build_turns([timeline(**TEXT), broken])

    assert [turn.turn for turn in turns] == ["t-1"]


def test_latency_errors_are_jarvis_errors_and_playback_ones_still_value_errors() -> None:
    assert issubclass(DriverError, JarvisError)
    assert issubclass(PlaybackTimingError, JarvisError)
    assert issubclass(PlaybackTimingError, ValueError)
