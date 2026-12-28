#!/usr/bin/env python3
"""Aggregate replay reports by case and synthesis policy for paired comparisons."""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any


def summarize(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize observed startup, worst pauses and token caps across repeats."""
    scenarios = {"immediate": reports}
    for name in reports[0]["buffering"]:
        scenarios[name] = [report["buffering"][name] for report in reports]
    playback = {
        name: {
            "first_audio_median_s": statistics.median(r["first_audio_s"] for r in rows),
            "max_supply_gap_s": max(r["max_supply_gap_s"] for r in rows),
            "max_silence_s": max(max(r["silences"], default=0.0) for r in rows),
        }
        for name, rows in scenarios.items()
    }
    return {
        "renders": len(reports),
        "max_mid_phrase_boundaries": max(len(r["mid_phrase_boundaries"]) for r in reports),
        "capped_renders": sum(r["model_diagnostics"]["capped_units"] > 0 for r in reports),
        "max_required_reserve_s": max(r["required_startup_reserve_s"] for r in reports),
        "playback": playback,
        "transcripts": [r["transcripts"] for r in reports],
    }


def main() -> None:
    """Read replay artifacts and write a machine-readable comparison matrix."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for path in sorted(args.reports.glob("*/report.json")):
        _, case, policy = path.parent.name.split("-", 2)
        groups[case, policy].append(json.loads(path.read_text()))
    if not groups:
        parser.error("No policy replay reports found; run test_tts_policy_replay.py first.")
    rows = [
        {"case": case, "policy": policy, **summarize(reports)}
        for (case, policy), reports in sorted(groups.items())
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"comparisons": rows}, indent=2) + "\n")


if __name__ == "__main__":
    main()
