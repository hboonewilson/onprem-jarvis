#!/usr/bin/env python3
"""Turn the bridge and speech logs into a p50/p90 stage table.

Step 1 of docs/plans/completed/plan-turn-latency-part-1.md. Reads the bridge's
log from Docker and the speech service's from the user journal (or files given
with --bridge-log / --speech-log), joins them per turn, and prints Markdown.

    .venv/bin/python scripts/turn-report.py --driver runs/latency.jsonl
    .venv/bin/python scripts/turn-report.py --since "2026-10-15 16:00"   # phone turns too

With --driver, only that run's turns are reported. Without it, every timed
turn in the window is, phone turns included. The window defaults to 24 hours.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from onprem_jarvis.latency.report import build_turns, parse_lines, render

BRIDGE_CONTAINER = "bridge-bridge-1"


def read(command: list[str]) -> list[str]:
    done = subprocess.run(command, capture_output=True, text=True, check=True)
    return (done.stdout + done.stderr).splitlines()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--driver", type=Path, help="a turn-driver results file")
    parser.add_argument("--since", help="log start, e.g. '2026-10-15 16:00' (local time)")
    parser.add_argument("--bridge-log", type=Path, help="read the bridge log from a file")
    parser.add_argument("--speech-log", type=Path, help="read the speech log from a file")
    args = parser.parse_args()

    driver = []
    if args.driver:
        lines = args.driver.read_text(encoding="utf-8").splitlines()
        driver = [json.loads(line) for line in lines if line.strip()]
    since = args.since or "24 hours ago"
    absolute = _absolute(since)
    stamp = absolute.isoformat() if absolute else since

    bridge_lines = (
        args.bridge_log.read_text().splitlines()
        if args.bridge_log
        else read(["docker", "logs", "--since", _docker_since(since), BRIDGE_CONTAINER])
    )
    speech_lines = (
        args.speech_log.read_text().splitlines()
        if args.speech_log
        else read(
            ["journalctl", "--user", "-u", "onprem-jarvis-speech", "-o", "cat", "--since", stamp]
        )
    )
    turns = build_turns(parse_lines(bridge_lines), parse_lines(speech_lines), driver)
    if driver:
        wanted = {str(r["turn"]) for r in driver}
        turns = [t for t in turns if t.turn in wanted]
    if not turns:
        print("No timed turns found. Is the bridge on a build that logs bridge.turn.timeline?")
        return 1
    print(render(turns), end="")
    return 0


def _absolute(since: str) -> datetime | None:
    """`since` as a time, or None for a phrase such as '24 hours ago'."""
    try:
        return datetime.fromisoformat(since)
    except ValueError:
        return None


def _docker_since(since: str) -> str:
    """Docker wants a timestamp or a Go duration, not journalctl's phrases."""
    if (absolute := _absolute(since)) is not None:
        return absolute.astimezone().isoformat()
    amount, unit = since.split()[:2]
    return f"{amount}{unit[0]}"


if __name__ == "__main__":
    sys.exit(main())
