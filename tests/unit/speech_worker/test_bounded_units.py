"""Bounded-unit experiment preserves text while limiting startup and later renders."""

from onprem_jarvis.speech_worker.units import UNIT_PAUSE_S, bounded_units


def test_long_first_sentence_splits_at_words_without_waiting_for_a_clause() -> None:
    text = (
        "Sunlight contains many colors and the tiny molecules in the atmosphere scatter blue light."
    )
    units = bounded_units([(text, 0.45)])
    assert len(units[0][0]) <= 60
    assert len(units) > 1
    assert " ".join(t for t, _ in units) == text
    assert units[-1][1] == 0.45
    assert all(pause == UNIT_PAUSE_S for _, pause in units[:-1])


def test_later_sentence_without_clauses_cannot_bypass_the_supply_budget() -> None:
    first = "The sky looks blue because of scattered light."
    later = (
        "Sunlight contains many colors and the tiny molecules scatter blue light across the sky."
    )
    units = bounded_units([(first, 0.12), (later, 0.0)])
    assert units[0] == (first, 0.12)
    assert len(units[1][0]) <= int(1.2 * len(first))
    assert all(len(text) <= 80 for text, _ in units)
    assert " ".join(text for text, _ in units) == first + " " + later
    assert units[-1][1] == 0


def test_first_following_unit_leaves_margin_for_the_observed_slow_word_sequence() -> None:
    first = "The sky looks blue because of scattered light."
    later = (
        "Sunlight contains many colors and the tiny molecules in the atmosphere scatter the "
        "shorter blue wavelengths more strongly than the longer red wavelengths so more blue "
        "light reaches your eyes from every direction."
    )
    units = bounded_units([(first, 0.12), (later, 0.0)])
    # The 55-character continuation took longer than the first unit could
    # cover, even though the old character model predicted it would fit.
    assert len(units[1][0]) <= len(first) + 2
    assert " ".join(t for t, _ in units) == first + " " + later


def test_clause_boundary_is_preferred_when_it_fits_the_budget() -> None:
    text = (
        "The sky looks blue in daylight, because small molecules scatter blue light very strongly."
    )
    assert bounded_units([(text, 0.0)])[0][0] == "The sky looks blue in daylight,"


def test_unbreakable_word_is_kept_intact_instead_of_losing_text() -> None:
    text = "x" * 120
    assert bounded_units([(text, 0.0)]) == [(text, 0.0)]


def test_long_word_can_exceed_budget_but_does_not_drag_the_whole_sentence_with_it() -> None:
    word = "x" * 90
    text = word + " followed by enough ordinary words to make another useful speech unit."
    units = bounded_units([(text, 0.0)])
    assert units[0][0] == word
    assert " ".join(t for t, _ in units) == text


def test_short_acknowledgement_joins_useful_words_but_not_the_whole_long_sentence() -> None:
    sentence = (
        "Sunlight contains many colors and the tiny molecules scatter blue light across the sky."
    )
    units = bounded_units([("Sure.", 0.12), (sentence, 0.0)])
    assert units[0][0].startswith("Sure. Sunlight")
    assert len(units[0][0]) <= 60
    assert " ".join(t for t, _ in units) == "Sure. " + sentence


def test_short_reply_and_empty_input_keep_their_existing_behavior() -> None:
    assert bounded_units([("Done.", 0.0)]) == [("Done.", 0.0)]
    assert bounded_units([]) == []
