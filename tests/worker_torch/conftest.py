"""Tests that need torch and qwen_tts: run them under the voice-models interpreter.

    cd ~/voice_models && .venv/bin/python -m pytest <repo>/tests/worker_torch

The project's own venv has no torch, so there this directory is skipped.
GPU tests skip without CUDA. Stop the resident speech service for this suite
and restart it afterward: even this tiny predictor's separate CUDA context can
exhaust the remaining memory after the resident worker has rendered long replies.
"""

from __future__ import annotations

import importlib.util
from typing import Any

import pytest

#: Collected only where torch and qwen_tts import (the voice-models venv).
collect_ignore_glob = (
    []
    if importlib.util.find_spec("torch") and importlib.util.find_spec("qwen_tts")
    else ["test_*.py"]
)

#: A predictor small enough for CPU tests, with the real one's structure:
#: grouped-query attention, 16 code groups, a talker wider than the predictor.
TINY: dict[str, Any] = {
    "hidden_size": 64,
    "intermediate_size": 128,
    "num_hidden_layers": 2,
    "num_attention_heads": 4,
    "num_key_value_heads": 2,
    "head_dim": 16,
    "vocab_size": 48,
    "num_code_groups": 16,
}
TALKER_HIDDEN = 96


def tiny_predictor(device: str = "cpu", talker_hidden: int = TALKER_HIDDEN) -> Any:
    """A seeded, random-weight code predictor in eval mode, using sdpa.

    A `talker_hidden` equal to the predictor's width gives it no projection, as
    in the real 0.6B model.
    """
    import torch
    from qwen_tts.core.models.configuration_qwen3_tts import (
        Qwen3TTSTalkerCodePredictorConfig,
        Qwen3TTSTalkerConfig,
    )
    from qwen_tts.core.models.modeling_qwen3_tts import (
        Qwen3TTSTalkerCodePredictorModelForConditionalGeneration as Predictor,
    )

    torch.manual_seed(0)
    config = Qwen3TTSTalkerCodePredictorConfig(**TINY)
    config._attn_implementation = "sdpa"
    talker = Qwen3TTSTalkerConfig(hidden_size=talker_hidden)
    return Predictor(config, talker).to(device).eval()


@pytest.fixture
def predictor() -> Any:
    return tiny_predictor()


def prompt(seed: int, device: str = "cpu", hidden: int = TALKER_HIDDEN, batch: int = 1) -> Any:
    """One frame's input: [batch, 2, talker hidden], as the talker builds it."""
    import torch

    generator = torch.Generator().manual_seed(seed)
    return torch.randn(batch, 2, hidden, generator=generator).to(device)


@pytest.fixture
def recording_synthesis(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, list[dict[str, Any]]]:
    """Use the real worker synthesis path with recorded calls and no GPU work."""
    import numpy as np

    from onprem_jarvis.speech_worker import models

    calls: list[dict[str, Any]] = []

    class FakeQwen:
        def generate_custom_voice(self, **kwargs: Any) -> tuple[list[np.ndarray], int]:
            calls.append(kwargs)
            return [np.zeros(2400, dtype=np.float32)], 24_000

    worker = models.ResidentModels.__new__(models.ResidentModels)
    worker._qwen = FakeQwen()
    monkeypatch.setattr(models, "_encode", lambda samples, rate, path: 0.0)
    return worker, calls
