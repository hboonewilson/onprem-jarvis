#!/usr/bin/env python3
"""Replay saved segment timings through causal policies, without LLM/GPU calls."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from onprem_jarvis.core.startup import StartupShadow


def replay(record: dict[str, Any], delay_s: float) -> list[dict[str, Any]]:
    """Stress later arrivals; policy sees each segment only when it arrives."""
    rows = []
    for reserve, predict in ((4, False), (6, False), (8, False), (6, True)):
        shadow = StartupShadow(reserve_s=reserve, predict=predict)
        complete = 0.0
        for index, segment in enumerate(record["segments"]):
            complete = float(segment["arrival_s"]) + (delay_s * index)
            duration = float(segment["diagnostics"]["audio_duration_seconds"])
            shadow.receive(complete, duration)
        rows.append(
            {
                "case": record["case"],
                "synthesis_policy": record["policy"],
                "reserve_s": reserve,
                "predict": predict,
                "late_delay_s": delay_s,
                **shadow.finish(complete),
            }
        )
    return rows


def main() -> None:
    """Write timing-only replay outcomes and aggregates."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    records = json.loads(args.manifest.read_text())["records"]
    rows = [row for record in records for delay in (0, 2, 5) for row in replay(record, delay)]
    summary = []
    for delay in (0, 2, 5):
        for reserve, predict in ((4, False), (6, False), (8, False), (6, True)):
            group = [
                r
                for r in rows
                if r["synthesis_policy"] == "sentences"
                and r["late_delay_s"] == delay
                and r["reserve_s"] == reserve
                and r["predict"] == predict
            ]
            summary.append(
                {
                    "delay_s": delay,
                    "reserve_s": reserve,
                    "predict": predict,
                    "renders": len(group),
                    "earlier": sum(r["saved_ms"] > 0 for r in group),
                    "stalls": sum(r["gap_ms"] > 0 for r in group),
                    "max_gap_ms": max(r["gap_ms"] for r in group),
                    "max_saved_ms": max(r["saved_ms"] for r in group),
                }
            )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "records": rows}, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
