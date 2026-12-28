"""The silence after each synthesis unit, as the reference renderer spaces them.

`render_longform_opus.py` joins a chunk's units with a 0.12 s pause and its
chunks with a 0.45 s pause. Stated per unit instead, the same spacing serves
both one whole file and one file per unit, so the two outputs sound the same.
Stdlib only, so it is tested in the project venv.

The resident worker's bounded-unit experiment uses a 60-character first
target and an 80-character later ceiling, with whole-word fallback cuts.
`ramp_units` remains the unchanged baseline for comparison and rollback.

`ramp_units` keeps the listener from waiting. Rendering takes about 0.6 s
per second of speech and playback at 1.25x about 0.8 s, so the first unit is
kept short (audio starts soon) and each later one no longer than the audio
already queued can cover while it renders. A unit too long is cut at a
clause, joined by the same pause the reference uses when it cuts a long
sentence at a comma (`split_synthesis_units`).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Final

# render_longform_opus.main()'s constants, mirrored because main() cannot be
# imported. Change them only together with the reference script.
UNIT_PAUSE_S: Final = 0.12
CHUNK_PAUSE_S: Final = 0.45

#: A first unit longer than this is cut at a clause: about 6 s of speech. No
#: later unit is cut shorter than this either.
FIRST_UNIT_CHARS: Final = 100
#: A first unit shorter than this joins the next: nothing renders as fast as
#: "Sure." plays, so a pause would follow it.
SHORT_FIRST_CHARS: Final = 40
#: How much longer than the queued audio a unit may be and still render before
#: it runs out: 0.8 s of playback per 0.6 s of render, less a margin for the
#: GPU's slower moments (measured 2026-10-16: 0.60-0.62 s per second).
PLAY_PER_RENDER: Final = 1.2
#: Neither part of a cut first unit is shorter than this, so none sounds clipped.
MIN_PART_CHARS: Final = 24
#: Where a sentence may be cut: after a comma, semicolon or colon.
_CLAUSE: Final = re.compile(r"(?<=[,;:])\s+")

# Experimental bounds keep the first useful audio short without letting a
# clause-free following sentence bypass the queued-audio budget.
BOUNDED_FIRST_CHARS: Final = 60
BOUNDED_MAX_CHARS: Final = 80
# A 1.2 character ratio still starved playback on the fixed corpus. Leave
# extra margin because equal character counts do not imply equal speech duration.
BOUNDED_PLAY_PER_RENDER: Final = 1.05
_SPACE: Final = re.compile(r"\s+")


def paused_units(chunks: Sequence[Sequence[str]]) -> list[tuple[str, float]]:
    """Each unit with the seconds of silence that follow it; none after the last.

    Args:
        chunks: Units grouped by renderer chunk, in speaking order.
    """
    groups = [list(units) for units in chunks if units]
    paused: list[tuple[str, float]] = []
    for index, units in enumerate(groups):
        between_chunks = CHUNK_PAUSE_S if index < len(groups) - 1 else 0.0
        paused.extend((unit, UNIT_PAUSE_S) for unit in units[:-1])
        paused.append((units[-1], between_chunks))
    return paused


def _cut(text: str, limit: int) -> tuple[str, str] | None:
    """Cut at the last clause within `limit`, else the first after; `None` if none fits."""
    cuts = [
        match.start()
        for match in _CLAUSE.finditer(text)
        if match.start() >= MIN_PART_CHARS and len(text) - match.end() >= MIN_PART_CHARS
    ]
    if not cuts:
        return None
    within = [cut for cut in cuts if cut <= limit]
    cut = within[-1] if within else cuts[0]
    return text[:cut].strip(), text[cut:].strip()


def _join_short_first(units: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    joined = list(units)
    while len(joined) > 1 and len(joined[0][0]) < SHORT_FIRST_CHARS:
        (first, _), (second, pause) = joined[0], joined[1]
        joined = [(f"{first} {second}", pause), *joined[2:]]
    return joined


def ramp_units(units: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    """Cut units so none is longer than the audio queued before it can cover.

    A first unit under `SHORT_FIRST_CHARS` joins the next. The first may be
    `FIRST_UNIT_CHARS`; each later one `PLAY_PER_RENDER` times the audio
    still queued, measured in characters, but never less than
    `FIRST_UNIT_CHARS`. A unit with no clause to cut at stays whole.
    """
    ramped: list[tuple[str, float]] = []
    queued = 0.0  # characters of audio ahead of the next unit, in render terms
    for text, pause in _join_short_first(units):
        while True:
            limit = FIRST_UNIT_CHARS if not ramped else max(int(queued), FIRST_UNIT_CHARS)
            parts = _cut(text, limit) if len(text) > limit else None
            piece, rest = parts if parts else (text, None)
            ramped.append((piece, UNIT_PAUSE_S if rest is not None else pause))
            queued = (
                PLAY_PER_RENDER * len(piece)
                if len(ramped) == 1
                else queued + (PLAY_PER_RENDER - 1) * len(piece)
            )
            if rest is None:
                break
            text = rest
    return ramped


def _bounded_cut(text: str, limit: int) -> tuple[str, str] | None:
    """Prefer a clause inside the budget, otherwise a whole-word boundary."""
    boundaries = [
        m
        for m in _SPACE.finditer(text)
        if m.start() >= MIN_PART_CHARS and len(text) - m.end() >= MIN_PART_CHARS
    ]
    if not boundaries:
        return None
    clauses = [m for m in boundaries if m.start() <= limit and text[m.start() - 1] in ",;:"]
    within = [m for m in boundaries if m.start() <= limit]
    # Going beyond the budget is allowed only when no whole-word cut fits
    # without creating a fragment shorter than MIN_PART_CHARS.
    cut = clauses[-1] if clauses else within[-1] if within else boundaries[0]
    return text[: cut.start()].strip(), text[cut.end() :].strip()


def bounded_units(units: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    """Start with a short useful unit, then bound renders by estimated queued audio.

    Clause boundaries take priority within the budget; word boundaries are the
    fallback. Unbreakable words and minimum fragment lengths can exceed a target.
    Content and existing final/chunk pauses are retained. The baseline policy
    remains `ramp_units` for controlled comparison.
    """
    bounded: list[tuple[str, float]] = []
    queued = 0.0
    for text, pause in _join_short_first(units):
        while True:
            limit = (
                BOUNDED_FIRST_CHARS
                if not bounded
                else max(MIN_PART_CHARS, min(int(queued), BOUNDED_MAX_CHARS))
            )
            parts = _bounded_cut(text, limit) if len(text) > limit else None
            piece, rest = parts if parts else (text, None)
            bounded.append((piece, UNIT_PAUSE_S if rest is not None else pause))
            queued = (
                BOUNDED_PLAY_PER_RENDER * len(piece)
                if len(bounded) == 1
                else (queued + (BOUNDED_PLAY_PER_RENDER - 1) * len(piece))
            )
            if rest is None:
                break
            text = rest
    return bounded
