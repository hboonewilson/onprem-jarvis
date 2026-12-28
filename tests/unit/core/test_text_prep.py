"""Tests for `onprem_jarvis.core.text_prep`."""

from __future__ import annotations

import time

import pytest

from onprem_jarvis.core.text_prep import prepare_for_speech, split_sentences

ROOMY = 1000


def test_prepare_plain_sentence_is_unchanged() -> None:
    assert prepare_for_speech("The build passed.", ROOMY) == "The build passed."


def test_prepare_drops_fenced_code_blocks() -> None:
    text = "Run this.\n```bash\nrm -rf build\n```\nThen retry."

    assert prepare_for_speech(text, ROOMY) == "Run this. Then retry."


def test_prepare_keeps_inline_code_content_without_backticks() -> None:
    assert prepare_for_speech("Call `make test` now.", ROOMY) == "Call make test now."


def test_prepare_replaces_links_with_their_text() -> None:
    text = "See [the docs](https://example.com/docs) first."

    assert prepare_for_speech(text, ROOMY) == "See the docs first."


def test_prepare_strips_emphasis_markers() -> None:
    text = "This is **very** _really_ *quite* ~~not~~ important."

    assert prepare_for_speech(text, ROOMY) == "This is very really quite not important."


def test_prepare_keeps_underscores_inside_identifiers() -> None:
    assert prepare_for_speech("Set max_spoken_chars.", ROOMY) == "Set max_spoken_chars."


def test_prepare_turns_heading_into_a_sentence() -> None:
    assert prepare_for_speech("## Summary\nAll good.", ROOMY) == "Summary. All good."


def test_prepare_strips_list_and_quote_markers() -> None:
    text = "- first item\n* second item\n1. third item\n> quoted"

    assert prepare_for_speech(text, ROOMY) == "first item. second item. third item. quoted."


def test_prepare_drops_tables_and_rules() -> None:
    text = "Results:\n| a | b |\n| --- | --- |\n| 1 | 2 |\n---\nDone."

    assert prepare_for_speech(text, ROOMY) == "Results: Done."


def test_prepare_drops_long_urls() -> None:
    text = "Open https://example.com/a/very/long/path?with=query to see."

    assert prepare_for_speech(text, ROOMY) == "Open to see."


def test_prepare_speaks_short_urls_without_their_scheme() -> None:
    assert prepare_for_speech("Visit https://example.com today.", ROOMY) == (
        "Visit example.com today."
    )


@pytest.mark.parametrize(
    "path",
    [
        "/home/user/notes.md",
        "~/notes/today.md",
        "./build/out.ogg",
        "src/onprem_jarvis/speech/api.py",
    ],
)
def test_prepare_drops_raw_paths(path: str) -> None:
    assert prepare_for_speech(f"I edited {path} for you.", ROOMY) == "I edited for you."


def test_prepare_speaks_a_short_url_with_a_path() -> None:
    """Review finding #8: the path pass used to delete what the URL pass kept."""
    text = "See https://github.com/foo/bar for details."

    assert prepare_for_speech(text, ROOMY) == "See github.com/foo/bar for details."


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("10/15/2026", "October 15, 2026"),
        ("1/5/2026", "January 5, 2026"),
        ("15/10/2026", "October 15, 2026"),
        ("10/15/26", "October 15, 2026"),
        ("2026/10/15", "October 15, 2026"),
        ("2026-10-15", "October 15, 2026"),
        ("2026-1-5", "January 5, 2026"),
    ],
)
def test_prepare_speaks_numeric_dates_as_words(written: str, spoken: str) -> None:
    """Qwen garbles 10/15/2026 and 2026-10-15; it says October 15, 2026 right."""
    assert prepare_for_speech(f"It is due on {written} at noon.", ROOMY) == (
        f"It is due on {spoken}, at noon."
    )


def test_prepare_puts_a_comma_after_a_mid_sentence_year() -> None:
    """Correct style, and Qwen ran away (15 s of noise) on the comma-less form."""
    text = "The release is 2026-11-03 and the review was 15/10/26."

    assert prepare_for_speech(text, ROOMY) == (
        "The release is November 3, 2026, and the review was October 15, 2026."
    )


def test_prepare_adds_no_comma_before_existing_punctuation() -> None:
    assert prepare_for_speech("Due 10/15/2026, then done.", ROOMY) == (
        "Due October 15, 2026, then done."
    )


def test_prepare_keeps_a_date_ending_a_sentence() -> None:
    assert prepare_for_speech("Due 10/15/2026.", ROOMY) == "Due October 15, 2026."


@pytest.mark.parametrize("text", ["13/13/2026", "2026-02-30", "0/5/2026", "3/4"])
def test_prepare_leaves_impossible_dates_and_fractions_alone(text: str) -> None:
    assert prepare_for_speech(f"See {text} here.", ROOMY) == f"See {text} here."


def test_prepare_keeps_single_slash_words() -> None:
    assert prepare_for_speech("Read and/or write.", ROOMY) == "Read and/or write."


def test_prepare_collapses_whitespace() -> None:
    assert prepare_for_speech("One   two\t three.", ROOMY) == "One two three."


def test_prepare_with_only_unspeakable_text_returns_empty_string() -> None:
    assert prepare_for_speech("```\ncode\n```\n| a |", ROOMY) == ""


def test_prepare_over_cap_keeps_whole_sentences_that_fit() -> None:
    text = "First short one. Second short one. Third would overflow the cap."

    assert prepare_for_speech(text, 40) == "First short one. Second short one."


@pytest.mark.parametrize(
    ("opening", "closing"),
    [('"', '"'), ("'", "'"), ("\u201c", "\u201d"), ("\u2018", "\u2019"), ("(", ")")],
)
def test_prepare_over_cap_ends_a_sentence_at_a_closing_quote_or_bracket(
    opening: str, closing: str
) -> None:
    text = f"She wrote, {opening}Stop here.{closing} Then she left the house."

    assert prepare_for_speech(text, 30) == f"She wrote, {opening}Stop here.{closing}"


def test_prepare_over_cap_with_one_long_sentence_cuts_at_a_word() -> None:
    text = "This single sentence keeps going well past the configured cap"

    result = prepare_for_speech(text, 30)

    assert result == "This single sentence keeps."
    assert len(result) <= 30


def test_prepare_with_non_positive_cap_raises_value_error() -> None:
    with pytest.raises(ValueError, match="max_chars"):
        prepare_for_speech("Hello.", 0)


def test_prepare_over_cap_with_one_unbroken_token_cuts_inside_it() -> None:
    assert prepare_for_speech("a" * 50, 10) == "aaaaaaaaa."


#: Far above a linear pass over 64 KiB, far below the quadratic backtracking
#: this guards against. Speech prep runs on the event loop, so a blow-up there
#: stalls the bridge for every client.
#:
#: Raised from 0.25 s on 2026-11-23, after the two densest cases failed on an
#: ARM dev machine at 0.39 s while prose took 0.045 s. The budget was close
#: enough to the real cost to measure the machine instead of the algorithm.
#: Catastrophic backtracking on 64 KiB runs for minutes, so a loose budget
#: still catches it, and only it.
_LINEAR_BUDGET_S = 3.0
_LONG = 64 * 1024


@pytest.mark.parametrize(
    "text",
    [
        "*a " * (_LONG // 3),
        "_a " * (_LONG // 3),
        "**a " * (_LONG // 4),
        "[" * _LONG,
        "[a](" * (_LONG // 4),
        "![" * (_LONG // 2),
        "`" * _LONG,
        "a/" * (_LONG // 2),
        "This is a sentence. " * (_LONG // 20),
    ],
    ids=[
        "stars",
        "underscores",
        "double-stars",
        "brackets",
        "link-opens",
        "images",
        "ticks",
        "slashes",
        "prose",
    ],
)
def test_prepare_adversarial_long_input_finishes_in_linear_time(text: str) -> None:
    started = time.perf_counter()
    prepare_for_speech(text, 200)

    assert time.perf_counter() - started < _LINEAR_BUDGET_S


def test_split_sentences_returns_each_sentence_with_its_punctuation() -> None:
    assert split_sentences("One thing. Two things! Three?") == [
        "One thing.",
        "Two things!",
        "Three?",
    ]


def test_split_sentences_keeps_a_closing_quote_with_its_sentence() -> None:
    assert split_sentences('She said, "Stop." Then she left.') == [
        'She said, "Stop."',
        "Then she left.",
    ]


def test_split_sentences_of_one_unpunctuated_run_is_that_run() -> None:
    assert split_sentences("no full stop here") == ["no full stop here"]


def test_split_sentences_drops_blank_pieces_and_surrounding_space() -> None:
    assert split_sentences("  One.   Two.  ") == ["One.", "Two."]


def test_split_sentences_of_nothing_is_empty() -> None:
    assert split_sentences("   ") == []
