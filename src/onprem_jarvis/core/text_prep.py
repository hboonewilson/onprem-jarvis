"""Shape agent reply text into something a speech engine can speak.

Agent replies are written for a screen: Markdown, code, tables, paths and
links. Read aloud those are noise at best, and long unbroken tokens feed Qwen's
runaway-repetition failure at worst. This module strips them and applies the
spoken-length cap. The full text stays on screen; this is only what is *said*.

It lives in `core` because both deployables need it and they never import each
other: this project's speech service shapes what it is sent
(`onprem_jarvis.speech.api`), while the bridge shapes replies itself when it drives a
speech service that does not (`onprem_jarvis.bridge.speech_openai`).

The per-unit token ceiling and the pauses are deliberately *not* here. The
resident worker runs the reference splitters and then ramps unit lengths
(`onprem_jarvis.speech_worker.units`); the cold engine runs `render_longform_opus.py`
unchanged. See `docs/design/design-speech-synthesis-units.md`.
"""

from __future__ import annotations

import datetime
import re
from typing import Final

#: URLs up to this length are spoken without their scheme; longer ones are dropped.
MAX_SPOKEN_URL_CHARS: Final = 30

#: A sentence ends at . ! or ?, possibly inside a closing quote or bracket.
#: `split_synthesis_units()` misses the quoted case, but it only groups text
#: into units; here a missed end cut a quoted reply mid-sentence.
_SENTENCE_BOUNDARY: Final = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][\"'\u201d\u2019)]))\s+")
_TERMINAL_PUNCTUATION: Final = (".", "!", "?", ":", ";", ",")
#: A token ends before trailing punctuation that belongs to the sentence.
_TOKEN_END: Final = r"(?=[.,;:!?)]*(?:\s|$))"

_FENCED_CODE: Final = re.compile(
    r"^[ \t]*(```|~~~)[^\n]*\n.*?(?:^[ \t]*\1[^\n]*$|\Z)", re.DOTALL | re.MULTILINE
)
_TABLE_OR_RULE: Final = re.compile(r"^\s*(?:\|.*|[-*_]{3,})\s*$")
_BLOCK_MARKER: Final = re.compile(r"^\s*(?:#{1,6}\s+|>\s?|(?:[-*+]|\d+[.)])\s+)")
_INLINE_CODE: Final = re.compile(r"`([^`]*)`")
# Every scan below stops at the next opener or within _SPAN characters, so a
# long line of unmatched markers stays linear. Unbounded, a 64 KiB run of `[`
# or `*a ` took ~11 s, and this runs on the speech service's event loop.
_SPAN: Final = 200
_LINK: Final = re.compile(r"!?\[([^\[\]]*)\]\([^()]*\)")
_PAIRED_EMPHASIS: Final = re.compile(rf"(\*\*|__|~~)(.{{1,{_SPAN}}}?)\1")
_SINGLE_EMPHASIS: Final = re.compile(rf"(?<![\w*])([*_])(?=\S)(.{{1,{_SPAN}}}?)(?<=\S)\1(?![\w*])")
_URL: Final = re.compile(r"https?://\S+?" + _TOKEN_END)
#: Starts only at a word start, so it never matches inside a URL. A token of
#: digits and slashes is a date (10/15/2026), not a path.
_PATH: Final = re.compile(
    r"(?<!\S)(?![\d/]+" + _TOKEN_END + r")"
    r"(?:(?:~|\.{1,2})?/\S+?|[^\s/]+/[^\s/]+/\S*?)" + _TOKEN_END
)
_WHITESPACE: Final = re.compile(r"\s+")
# Qwen garbles numeric dates ("10/15/2026" came back as nonsense, "2026-10-15"
# as "2026-10-08-15") but says "October 15, 2026" right, so dates become words.
_SLASH_DATE: Final = re.compile(r"(?<![\w/])(\d{1,4})/(\d{1,2})/(\d{2,4})(?![\w/])")
_ISO_DATE: Final = re.compile(r"(?<![\w-])(\d{4})-(\d{1,2})-(\d{1,2})(?![\w-])")
_MONTHS: Final = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def prepare_for_speech(text: str, max_chars: int) -> str:
    """Strip screen-only formatting and cap the length of what will be spoken.

    Args:
        text: Reply text as the agent wrote it, usually Markdown.
        max_chars: Spoken-length cap. Whole sentences are kept while they fit.

    Returns:
        Plain sentences of at most `max_chars` characters, or an empty string
        when nothing speakable remains.

    Raises:
        ValueError: If `max_chars` is not positive.
    """
    if max_chars <= 0:
        raise ValueError(f"max_chars must be positive, got {max_chars}")
    without_code = _FENCED_CODE.sub("", text)
    lines = (_speakable_line(line) for line in without_code.splitlines())
    return _cap(" ".join(line for line in lines if line), max_chars)


def split_sentences(text: str) -> list[str]:
    """Split prepared speech text into sentences, one spoken unit each.

    For a speech service that renders a whole request before answering: the
    caller sends one sentence at a time so playback can start on the first.

    Args:
        text: Text already shaped by `prepare_for_speech`.

    Returns:
        The sentences in order, each stripped and keeping its own punctuation;
        empty when there is nothing to say.
    """
    return [piece for raw in _SENTENCE_BOUNDARY.split(text) if (piece := raw.strip())]


def _speakable_line(line: str) -> str:
    """Reduce one Markdown line to plain speech, ending in punctuation."""
    if _TABLE_OR_RULE.match(line):
        return ""
    line = _BLOCK_MARKER.sub("", line)
    line = _INLINE_CODE.sub(r"\1", line)
    line = _LINK.sub(r"\1", line)
    line = _PAIRED_EMPHASIS.sub(r"\2", line)
    line = _SINGLE_EMPHASIS.sub(r"\2", line)
    line = _ISO_DATE.sub(lambda m: _with_year_comma(m, _date_words(m[1], m[2], m[3])), line)
    line = _SLASH_DATE.sub(lambda m: _with_year_comma(m, _slash_date_words(m)), line)
    # Paths before URLs: a shortened URL like github.com/a/b looks like a path.
    line = _PATH.sub("", line)
    line = _URL.sub(_speak_url, line)
    line = _WHITESPACE.sub(" ", line).strip()
    if line and not line.endswith(_TERMINAL_PUNCTUATION):
        line += "."
    return line


def _with_year_comma(match: re.Match[str], spoken: str | None) -> str:
    """The spoken date, with the comma style wants after a mid-sentence year."""
    if spoken is None:
        return match.group(0)
    rest = match.string[match.end() :]
    return f"{spoken}," if rest[:1] == " " and rest[1:2].isalnum() else spoken


def _slash_date_words(match: re.Match[str]) -> str | None:
    """Year first if four digits; else US month/day unless the first is over 12."""
    first, second, third = match.groups()
    if len(first) == 4:
        spoken = _date_words(first, second, third) if len(third) <= 2 else None
    elif len(first) <= 2:
        month, day = (second, first) if int(first) > 12 else (first, second)
        spoken = _date_words(third, month, day)
    else:
        spoken = None
    return spoken


def _date_words(year: str, month: str, day: str) -> str | None:
    """`October 15, 2026`, or None when the numbers are not a real date."""
    full_year = int(year) + 2000 if len(year) == 2 else int(year)
    try:
        date = datetime.date(full_year, int(month), int(day))
    except ValueError:
        return None
    return f"{_MONTHS[date.month - 1]} {date.day}, {date.year}"


def _speak_url(match: re.Match[str]) -> str:
    """Keep a short URL without its scheme; drop a long one."""
    url = match.group(0)
    if len(url) > MAX_SPOKEN_URL_CHARS:
        return ""
    return url.split("://", 1)[1]


def _cap(text: str, max_chars: int) -> str:
    """Keep whole sentences up to `max_chars`, else cut the first at a word."""
    if len(text) <= max_chars:
        return text
    kept = ""
    for sentence in _SENTENCE_BOUNDARY.split(text):
        candidate = f"{kept} {sentence}".strip()
        if len(candidate) > max_chars:
            break
        kept = candidate
    if kept:
        return kept
    # Leave room for the full stop, so the cut still reads as a sentence.
    head = text[: max_chars - 1]
    words = head.rsplit(" ", 1)[0] if " " in head else head
    return words.rstrip(",;:") + "."
