"""Default preservation and explicit bounded comparison keep generation settings."""

from pathlib import Path
from typing import Any

import pytest

from onprem_jarvis.speech_worker import models


def test_resident_worker_renders_bounded_units_without_changing_generation_settings(
    recording_synthesis: tuple[models.ResidentModels, list[dict[str, Any]]], tmp_path: Path
) -> None:
    worker, calls = recording_synthesis
    text = (
        "Sunlight contains many colors and the tiny molecules in the atmosphere scatter blue light."
    )
    worker.synthesize(
        text,
        tmp_path / "speech.ogg",
        "Aiden",
        "Calm voice.",
        lambda: False,
        unit_policy="bounded",
    )
    assert len(calls) > 1
    assert len(calls[0]["text"]) <= 60
    assert " ".join(c["text"] for c in calls) == text
    assert all(c["speaker"] == "Aiden" and c["instruct"] == "Calm voice." for c in calls)
    assert all(c["do_sample"] is False and c["subtalker_dosample"] is False for c in calls)


def test_resident_worker_default_preserves_whole_thought_and_generation_settings(
    recording_synthesis: tuple[models.ResidentModels, list[dict[str, Any]]], tmp_path: Path
) -> None:
    worker, calls = recording_synthesis
    text = (
        "Sure. We can wait for a complete thought before starting to speak "
        "so the listener hears a coherent answer."
    )
    diagnostics = worker.synthesize(
        text,
        tmp_path / "speech.ogg",
        "Aiden",
        "Calm voice.",
        lambda: False,
    )
    assert [call["text"] for call in calls] == [text]
    assert calls[0]["max_new_tokens"] == models.token_budget(text)
    assert calls[0]["do_sample"] is False and calls[0]["subtalker_dosample"] is False
    assert (calls[0]["speaker"], calls[0]["instruct"]) == ("Aiden", "Calm voice.")
    assert diagnostics["sentence_units"] == 1.0


def test_resident_worker_diagnostics_advertise_sentence_preserving_default(
    recording_synthesis: tuple[models.ResidentModels, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, _ = recording_synthesis
    worker._predictor = {}
    monkeypatch.setattr(models.torch.cuda, "memory_allocated", lambda: 0)
    monkeypatch.setattr(models.torch.cuda, "memory_reserved", lambda: 0)
    diagnostics = worker.diagnostics()
    assert diagnostics["sentence_units"] == 1.0
    assert diagnostics["bounded_units"] == 0.0
    assert diagnostics["sentence_target_chars"] == 220.0
