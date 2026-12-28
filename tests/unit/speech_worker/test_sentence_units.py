"""Conversational units keep complete thoughts instead of meeting a startup target."""

import pytest

from onprem_jarvis.speech_worker.sentences import sentence_units


@pytest.mark.parametrize(
    "text",
    [
        "Paris is the capital of France.",
        "Sunlight contains many colors and the tiny molecules in the atmosphere scatter "
        "the shorter blue wavelengths more strongly than the longer red wavelengths.",
        "Café conversations can sound natural — even when someone says déjà vu.",
        "A reply without terminal punctuation should remain one complete generation",
    ],
)
def test_sentence_units_coherent_sentence_stays_one_generation(text: str) -> None:
    assert sentence_units(text) == [(text, 0.0)]


def test_sentence_units_complete_sentences_have_only_existing_sentence_boundaries() -> None:
    first = "This first sentence carries enough context to be spoken naturally."
    second = "The next sentence continues the conversation."
    assert sentence_units(f"{first} {second}") == [(first, 0.12), (second, 0.0)]


@pytest.mark.parametrize("opener", ["Sure.", "That works.", "Yes!", "Okay..."])
def test_sentence_units_tiny_opener_joins_next_thought_without_word_cuts(opener: str) -> None:
    text = f"{opener} We can wait for a complete thought before starting to speak."
    assert sentence_units(text) == [(text, 0.0)]


@pytest.mark.parametrize(
    "text",
    [
        "Dr. Smith measured 3.5 volts at 10 a.m. and found a stable result.",
        "Mr. Jones and Prof. Brown spoke to Mrs. Smith about the result.",
        "J. R. Smith works in the U.S. Navy and writes clearly.",
        "We need an example, e.g. a short sentence, to demonstrate the result.",
        "The meeting is October 23, 2026, at 10 p.m. in the next room.",
    ],
)
def test_sentence_units_abbreviations_numbers_and_dates_remain_connected(text: str) -> None:
    assert sentence_units(text) == [(text, 0.0)]


@pytest.mark.parametrize("closing", ['"', "”", ")", "]"])
def test_sentence_units_quoted_sentence_keeps_closing_punctuation(closing: str) -> None:
    first = f"She explained that the whole sentence needs to stay together.{closing}"
    second = "Then we continued with the conversation."
    assert sentence_units(f"{first} {second}") == [(first, 0.12), (second, 0.0)]


def test_sentence_units_oversized_sentence_uses_clauses_before_arbitrary_words() -> None:
    first = "This opening clause explains the important context for the listener,"
    second = "and the remaining clause carries the rest of the explanation."
    assert sentence_units(f"{first} {second}", max_chars=80) == [(first, 0.12), (second, 0.0)]


def test_sentence_units_oversized_clause_free_input_preserves_text_and_token_protection() -> None:
    text = " ".join(["coherent"] * 45)
    assert sentence_units(text, max_chars=80) == [(text, 0.0)]


def test_sentence_units_date_comma_does_not_create_a_false_clause_cut() -> None:
    text = "The scheduled meeting will take place on October 23, 2026 with the full team."
    assert sentence_units(text, max_chars=40) == [(text, 0.0)]


def test_sentence_units_whitespace_is_normalized_without_losing_words() -> None:
    assert sentence_units("  A short\nanswer\twith spaces.  ") == [
        ("A short answer with spaces.", 0.0)
    ]


def test_sentence_units_empty_input_produces_no_audio_units() -> None:
    assert sentence_units(" \n\t") == []


@pytest.mark.parametrize("max_chars", [0, -1])
def test_sentence_units_invalid_target_is_rejected(max_chars: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        sentence_units("A complete thought.", max_chars=max_chars)


def test_sentence_units_sentence_ending_in_number_remains_a_real_boundary() -> None:
    first = "The expected reference number for this meeting is 2026."
    second = "Then we continue with the next thought."
    assert sentence_units(f"{first} {second}") == [(first, 0.12), (second, 0.0)]
