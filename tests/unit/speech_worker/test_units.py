"""How a reply's units are paused, shared by whole-file and per-segment output."""

from __future__ import annotations

from onprem_jarvis.speech_worker.units import CHUNK_PAUSE_S, UNIT_PAUSE_S, paused_units, ramp_units


def test_units_in_one_chunk_pause_between_and_not_after_the_last() -> None:
    assert paused_units([["One.", "Two.", "Three."]]) == [
        ("One.", UNIT_PAUSE_S),
        ("Two.", UNIT_PAUSE_S),
        ("Three.", 0.0),
    ]


def test_the_last_unit_of_a_chunk_takes_the_chunk_pause() -> None:
    assert paused_units([["One.", "Two."], ["Three."]]) == [
        ("One.", UNIT_PAUSE_S),
        ("Two.", CHUNK_PAUSE_S),
        ("Three.", 0.0),
    ]


def test_empty_chunks_are_skipped() -> None:
    assert paused_units([[], ["Only."], []]) == [("Only.", 0.0)]


# Units ramp up: the first is short so audio starts soon, and each later one
# is no longer than the audio already queued can cover while it renders
# (rendering takes about 0.6 s per second of speech, playback at 1.25x 0.8 s),
# so no unit makes the listener wait.

LONG = (
    "Columbia, Missouri is overcast and fifty degrees right now, feeling like forty-two, "
    "with brisk north-northwest winds around nineteen miles per hour."
)


def clauses(*lengths: int) -> str:
    """A sentence of comma-ended clauses of these lengths, the last ending in a period."""
    parts = [("w" * (n - 1)) + "," for n in lengths[:-1]] + [("w" * (lengths[-1] - 1)) + "."]
    return " ".join(parts)


def test_ramp_leaves_short_units_alone() -> None:
    units = [("The build passed and the deploy is live now.", 0.12), ("Nothing else changed.", 0.0)]

    assert ramp_units(units) == units


def test_ramp_cuts_a_long_first_sentence_at_its_last_clause_within_reach() -> None:
    units = [(LONG, 0.45), ("Next.", 0.0)]

    assert ramp_units(units) == [
        (
            "Columbia, Missouri is overcast and fifty degrees right now, feeling like forty-two,",
            UNIT_PAUSE_S,
        ),
        ("with brisk north-northwest winds around nineteen miles per hour.", 0.45),
        ("Next.", 0.0),
    ]


def test_ramp_cuts_a_later_unit_the_queued_audio_cannot_cover() -> None:
    """The pause the user heard: a short first unit, then a long one still rendering."""
    first = clauses(90)
    second = clauses(60, 45, 45, 47)  # cuts after 60, 106 and 152 characters

    units = ramp_units([(first, 0.12), (second, 0.0)])

    # The second may be 1.2 x 90 = 108 characters: cut after 106, the rest fits after.
    assert [len(text) for text, _ in units] == [90, 106, 93]
    assert [pause for _, pause in units] == [0.12, UNIT_PAUSE_S, 0.0]


def test_ramp_lets_units_grow_as_audio_piles_up() -> None:
    units = ramp_units([(clauses(100), 0.12), (clauses(120), 0.12), (clauses(140), 0.0)])

    assert [len(text) for text, _ in units] == [100, 120, 140]


def test_ramp_never_cuts_a_later_unit_below_the_first_units_size() -> None:
    units = ramp_units([(clauses(50), 0.12), (clauses(95, 40), 0.0)])

    # 1.2 x 50 = 60 would leave too little to say; 100 is the floor.
    assert [len(text) for text, _ in units] == [50, 95, 40]


def test_ramp_joins_a_very_short_first_sentence_to_the_next() -> None:
    """Nothing renders as fast as "Sure." plays, so a pause would follow it."""
    units = ramp_units(
        [("Sure thing.", 0.12), ("The build passed.", 0.45), ("It is live now.", 0.0)]
    )

    # Still under 40 after one join, so it takes the next too.
    assert units == [("Sure thing. The build passed. It is live now.", 0.0)]


def test_ramp_joins_then_cuts_if_the_joined_first_unit_is_long() -> None:
    units = ramp_units([("Sure.", 0.12), (clauses(80, 60), 0.0)])

    assert [text[:12] for text, _ in units] == ["Sure. wwwwww", "wwwwwwwwwwww"]
    assert [len(text) for text, _ in units] == [86, 60]


def test_ramp_keeps_a_short_reply_that_is_all_there_is() -> None:
    assert ramp_units([("Done.", 0.0)]) == [("Done.", 0.0)]


def test_ramp_never_leaves_a_scrap() -> None:
    """A clause too near either end makes a part that sounds clipped."""
    text = "Yes, " + "x" * 120 + ", ok."

    assert ramp_units([(text, 0.0)]) == [(text, 0.0)]


def test_ramp_without_a_clause_in_reach_takes_the_first_one_after() -> None:
    text = "word " * 25 + "and then, " + "more words " * 6
    head, tail = ramp_units([(text, 0.0)])

    assert head[0].endswith("and then,")
    assert tail[0].startswith("more words")


def test_ramp_without_any_clause_keeps_the_sentence() -> None:
    text = ("word " * 40).strip()

    assert ramp_units([(text, 0.0)]) == [(text, 0.0)]


def test_ramp_of_nothing_is_nothing() -> None:
    assert ramp_units([]) == []
