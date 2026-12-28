"""Sentence-preserving synthesis units for an explicit continuity experiment.

The target limits clause grouping, not word count: a clause-free sentence can
exceed it. The speech API's spoken cap and Qwen's token budget remain the hard
protections. Stdlib only so boundary behavior is testable without torch.
"""

from __future__ import annotations

import re
from typing import Final

from onprem_jarvis.speech_worker.units import SHORT_FIRST_CHARS, UNIT_PAUSE_S

SENTENCE_TARGET_CHARS: Final = 220
_END: Final = re.compile(r"""[.!?]+["'\u201d\u2019)\]]*(?=\s|$)""")
_TOKEN: Final = re.compile(r"([A-Za-z][A-Za-z.]*)$")
_DOTTED: Final = re.compile(r"(?:[A-Za-z]\.)+[A-Za-z]?$")
_CLAUSE: Final = re.compile(r"(?<=[,;:])\s+(?!\d)")
_TITLES: Final = frozenset({"dr", "mr", "mrs", "ms", "prof", "sr", "jr", "st", "vs", "etc"})


def sentence_units(text: str, max_chars: int = SENTENCE_TARGET_CHARS) -> list[tuple[str, float]]:
    """Keep sentences whole, splitting oversized ones only at clause punctuation.

    Tiny openers join the next unit so filler does not play before its thought.
    Titles, initials and dotted abbreviations are conservatively kept with the
    following text; ambiguous cases may merge sentences rather than split a name.
    No natural boundary means a longer generation, never an arbitrary word cut.

    Args:
        text: Prepared spoken text, normally capped by the speech HTTP API.
        max_chars: Target for grouping clauses in an oversized sentence.

    Raises:
        ValueError: The clause grouping target is not positive.
    """
    if max_chars <= 0:
        raise ValueError("The sentence grouping target must be positive.")
    normalized = " ".join(text.split())
    units = [part for sentence in _sentences(normalized) for part in _clauses(sentence, max_chars)]
    while len(units) > 1 and len(units[0]) < SHORT_FIRST_CHARS:
        units[:2] = [f"{units[0]} {units[1]}"]
    return [
        (unit, UNIT_PAUSE_S if index < len(units) - 1 else 0.0) for index, unit in enumerate(units)
    ]


def _sentences(text: str) -> list[str]:
    units: list[str] = []
    start = 0
    for end in _END.finditer(text):
        if text[end.start()] == "." and _is_abbreviation(text[: end.start()]):
            continue
        units.append(text[start : end.end()].strip())
        start = end.end()
    if tail := text[start:].strip():
        units.append(tail)
    return units


def _is_abbreviation(prefix: str) -> bool:
    token = _TOKEN.search(prefix)
    if token is None:
        return False
    word = token[1]
    return len(word) == 1 or word.lower() in _TITLES or _DOTTED.fullmatch(word) is not None


def _clauses(sentence: str, target: int) -> list[str]:
    if len(sentence) <= target:
        return [sentence]
    grouped: list[str] = []
    current = ""
    for clause in _CLAUSE.split(sentence):
        joined = f"{current} {clause}".strip()
        if current and len(joined) > target:
            grouped.append(current)
            current = clause
        else:
            current = joined
    grouped.append(current)
    return grouped
