#!/usr/bin/env python3
"""Render bounded and sentence-preserving policies under one exclusive GPU lock.

Run under the voice-models interpreter, from its directory, with the normal
speech service stopped. A single ResidentModels instance serves both policies;
this script never contacts an LLM or changes the normal worker default.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transcribe_opus import gpu_lock

from onprem_jarvis.speech_worker.models import ResidentModels, UnitPolicy
from onprem_jarvis.speech_worker.protocol import segment_path

INSTRUCTION = "Speak clearly in a calm, friendly tone."
SPEAKER = "Aiden"
POLICIES: tuple[UnitPolicy, ...] = ("bounded", "sentences")


def render_case(
    model: ResidentModels, case: dict[str, str], policy: UnitPolicy, directory: Path
) -> dict[str, Any]:
    """Save every real encoded unit with model-side elapsed delivery times."""
    directory.mkdir(parents=True, exist_ok=False)
    output = directory / "speech.ogg"
    segments: list[dict[str, Any]] = []
    started = time.monotonic()

    def delivered(index: int, text: str, diagnostics: dict[str, float]) -> None:
        segments.append(
            {
                "arrival_s": time.monotonic() - started,
                "text": text,
                "file": str(segment_path(output, index).resolve()),
                "diagnostics": diagnostics,
            }
        )

    diagnostics = model.synthesize(
        case["spoken"],
        output,
        SPEAKER,
        INSTRUCTION,
        lambda: False,
        delivered,
        unit_policy=policy,
    )
    transcripts = [model.transcribe(Path(segment["file"]), "en")[0] for segment in segments]
    return {
        "transcripts": transcripts,
        "case": case["name"],
        "policy": policy,
        "text": case["text"],
        "spoken": case["spoken"],
        "segments": segments,
        "diagnostics": diagnostics,
    }


def main() -> None:
    """Load one model pair and alternate policy order across fixed test cases."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    args.out.mkdir(parents=True, exist_ok=False)
    cases = json.loads(args.fixtures.read_text())
    with gpu_lock(timeout_seconds=10):
        model = ResidentModels()
        compare(model, cases, args.out, args.repeat, args.fixtures)


def compare(
    model: ResidentModels, cases: list[dict[str, str]], out: Path, repeats: int, fixtures: Path
) -> None:
    """Alternate policy order, checkpointing results after every completed render."""
    records = []
    metadata = {
        "voice": SPEAKER,
        "instruction": INSTRUCTION,
        "fixtures_sha256": hashlib.sha256(fixtures.read_bytes()).hexdigest(),
        "worker": model.diagnostics(),
        "records": records,
    }
    for repeat in range(repeats):
        order = POLICIES if repeat % 2 == 0 else tuple(reversed(POLICIES))
        for case in cases:
            if not case["spoken"]:
                continue
            for policy in order:
                record = render_case(model, case, policy, out / f"{repeat}-{case['name']}-{policy}")
                record["repeat"] = repeat
                records.append(record)
                (out / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
                print(
                    json.dumps(
                        {
                            "case": case["name"],
                            "policy": policy,
                            "repeat": repeat,
                            "units": len(record["segments"]),
                            "seconds": record["diagnostics"]["synthesis_seconds"],
                        }
                    ),
                    flush=True,
                )


if __name__ == "__main__":
    main()
