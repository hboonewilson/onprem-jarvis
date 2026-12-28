"""The code predictor's fixed-shape loop and its CUDA graph, against `generate()`."""

from __future__ import annotations

import logging
from typing import Any

import pytest
import torch

from onprem_jarvis.speech_worker.predictor import (
    FastPredictorGenerate,
    GreedyPredictor,
    StaticPredictorCache,
    capture_graph,
    install_predictor_graph,
)

from .conftest import TINY, prompt, tiny_predictor

STEPS = 15
needs_cuda = pytest.mark.skipif(not torch.cuda.is_available(), reason="needs CUDA")


def generate_codes(predictor: Any, embeds: torch.Tensor) -> torch.Tensor:
    """Codes from the predictor's own generate, called exactly as the talker calls it."""
    with torch.no_grad():
        return predictor.generate(
            inputs_embeds=embeds,
            max_new_tokens=STEPS,
            do_sample=False,
            top_p=None,
            top_k=None,
            temperature=None,
            output_hidden_states=True,
            return_dict_in_generate=True,
        ).sequences


def cache(layers: int = 2, length: int = 4, batch: int = 1) -> StaticPredictorCache:
    return StaticPredictorCache(
        layers=layers,
        kv_heads=2,
        head_dim=3,
        length=length,
        device="cpu",
        dtype=torch.float32,
        batch=batch,
    )


def test_static_cache_update_returns_all_cached_entries_at_exact_length() -> None:
    kv = cache()
    first = torch.ones(1, 2, 2, 3)
    kv.update(first, first * 2, 0)
    keys, values = kv.update(torch.full((1, 2, 1, 3), 5.0), torch.full((1, 2, 1, 3), 6.0), 0)
    assert keys.shape == (1, 2, 3, 3)
    assert torch.equal(keys[:, :, 2], torch.full((1, 2, 3), 5.0))
    assert torch.equal(values[:, :, :2], first * 2)


def test_static_cache_holds_a_whole_batch() -> None:
    kv = cache(batch=3)
    step = torch.arange(3.0).reshape(3, 1, 1, 1).expand(3, 2, 2, 3)
    keys, _ = kv.update(step, step, 0)
    assert keys.shape == (3, 2, 2, 3)
    assert torch.equal(keys, step)


def test_static_cache_tracks_each_layer_separately() -> None:
    kv = cache()
    kv.update(torch.ones(1, 2, 2, 3), torch.ones(1, 2, 2, 3), 0)
    assert (kv.get_seq_length(0), kv.get_seq_length(1)) == (2, 0)


def test_static_cache_reset_starts_the_next_frame_empty() -> None:
    kv = cache()
    kv.update(torch.ones(1, 2, 2, 3), torch.ones(1, 2, 2, 3), 0)
    kv.reset()
    keys, _ = kv.update(torch.zeros(1, 2, 1, 3), torch.zeros(1, 2, 1, 3), 0)
    assert keys.shape == (1, 2, 1, 3)


def test_static_cache_update_past_its_length_raises() -> None:
    kv = cache(length=2)
    kv.update(torch.ones(1, 2, 2, 3), torch.ones(1, 2, 2, 3), 0)
    with pytest.raises(ValueError, match="holds 2 positions"):
        kv.update(torch.ones(1, 2, 1, 3), torch.ones(1, 2, 1, 3), 0)


@pytest.mark.parametrize("seed", range(5))
def test_greedy_predictor_codes_match_generate(predictor: Any, seed: int) -> None:
    embeds = prompt(seed)
    with torch.no_grad():
        codes = GreedyPredictor.for_predictor(predictor).run(embeds)
    assert torch.equal(codes, generate_codes(predictor, embeds))


@pytest.mark.parametrize("batch", [2, 3, 4])
def test_greedy_predictor_batch_codes_match_generate(predictor: Any, batch: int) -> None:
    embeds = prompt(7, batch=batch)
    with torch.no_grad():
        codes = GreedyPredictor.for_predictor(predictor, batch=batch).run(embeds)
    assert codes.shape == (batch, STEPS)
    assert torch.equal(codes, generate_codes(predictor, embeds))


def test_greedy_predictor_second_frame_still_matches_generate(predictor: Any) -> None:
    loop = GreedyPredictor.for_predictor(predictor)
    with torch.no_grad():
        loop.run(prompt(1))
        codes = loop.run(prompt(2))
    assert torch.equal(codes, generate_codes(predictor, prompt(2)))


def test_greedy_predictor_returns_one_code_per_remaining_group(predictor: Any) -> None:
    with torch.no_grad():
        codes = GreedyPredictor.for_predictor(predictor).run(prompt(0))
    assert codes.shape == (1, STEPS)
    assert codes.dtype == torch.long


def fast_generate(predictor: Any) -> FastPredictorGenerate:
    loops = {size: GreedyPredictor.for_predictor(predictor, batch=size).run for size in (1, 2)}
    return FastPredictorGenerate(loops, predictor.generate, steps=STEPS)


def test_fast_generate_greedy_call_returns_loop_codes_as_sequences(predictor: Any) -> None:
    with torch.no_grad():
        result = fast_generate(predictor)(
            inputs_embeds=prompt(3), max_new_tokens=STEPS, do_sample=False, top_k=None
        )
    assert torch.equal(result.sequences, generate_codes(predictor, prompt(3)))


def test_fast_generate_serves_a_captured_batch_size(predictor: Any) -> None:
    embeds = prompt(8, batch=2)
    with torch.no_grad():
        result = fast_generate(predictor)(
            inputs_embeds=embeds, max_new_tokens=STEPS, do_sample=False
        )
    assert torch.equal(result.sequences, generate_codes(predictor, embeds))


@pytest.mark.parametrize(
    ("embeds", "do_sample", "max_new_tokens"),
    [
        (prompt(0), True, STEPS),
        (torch.cat([prompt(0), prompt(1)]), False, STEPS),
        (prompt(0), False, STEPS - 1),
    ],
    ids=["sampling", "uncaptured-batch", "other-length"],
)
def test_fast_generate_call_it_cannot_serve_goes_to_original(
    embeds: torch.Tensor, do_sample: bool, max_new_tokens: int
) -> None:
    calls: list[dict[str, Any]] = []

    def original(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "original"

    def loop(_: torch.Tensor) -> torch.Tensor:
        raise AssertionError("the loop must not serve this call")

    fast = FastPredictorGenerate({1: loop, 3: loop}, original, steps=STEPS)
    result = fast(inputs_embeds=embeds, max_new_tokens=max_new_tokens, do_sample=do_sample, top_k=5)
    assert result == "original"
    assert calls[0]["top_k"] == 5


class Talker:
    """Holds a predictor, as Qwen's talker does."""

    def __init__(self, predictor: Any) -> None:
        self.code_predictor = predictor


def loop_capture(captured: list[int]) -> Any:
    def capture(predictor: Any, batch: int) -> Any:
        captured.append(batch)
        return GreedyPredictor.for_predictor(predictor, batch=batch).run

    return capture


def test_install_replaces_generate_and_reports_the_graph_on(predictor: Any) -> None:
    talker = Talker(predictor)
    captured: list[int] = []
    diagnostics = install_predictor_graph(talker, capture=loop_capture(captured))
    assert isinstance(talker.code_predictor.generate, FastPredictorGenerate)
    assert captured == [1]
    assert diagnostics["predictor_graph"] == 1.0
    assert diagnostics["predictor_graph_max_batch"] == 1.0
    assert diagnostics["predictor_capture_seconds"] >= 0.0


def test_install_captures_every_requested_batch_size(predictor: Any) -> None:
    talker = Talker(predictor)
    captured: list[int] = []
    diagnostics = install_predictor_graph(talker, batches=(1, 2, 4), capture=loop_capture(captured))
    embeds = prompt(9, batch=4)
    with torch.no_grad():
        result = talker.code_predictor.generate(
            inputs_embeds=embeds, max_new_tokens=STEPS, do_sample=False
        )
    assert captured == [1, 2, 4]
    assert diagnostics["predictor_graph_max_batch"] == 4.0
    assert torch.equal(result.sequences, generate_codes(predictor, embeds))


def test_install_capture_failure_keeps_original_generate_and_warns(
    predictor: Any, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_: Any, batch: int) -> Any:
        if batch == 2:
            raise RuntimeError("capture failed")
        return lambda embeds: embeds

    talker = Talker(predictor)
    original = predictor.generate
    with caplog.at_level(logging.WARNING):
        diagnostics = install_predictor_graph(talker, batches=(1, 2), capture=broken)
    assert talker.code_predictor.generate == original
    assert diagnostics == {"predictor_graph": 0.0}
    record = next(
        r for r in caplog.records if r.message == "speech_worker.predictor.capture_failed"
    )
    assert record.error_type == "RuntimeError"


@needs_cuda
@pytest.mark.parametrize("seed", range(3))
def test_captured_graph_codes_match_generate_on_gpu(seed: int) -> None:
    predictor = tiny_predictor("cuda")
    run = capture_graph(predictor)
    embeds = prompt(seed, "cuda")
    with torch.no_grad():
        codes = run(embeds)
    assert torch.equal(codes, generate_codes(predictor, embeds))


@needs_cuda
@pytest.mark.parametrize("batch", [2, 3, 4])
def test_captured_batch_graph_codes_match_generate_on_gpu(batch: int) -> None:
    predictor = tiny_predictor("cuda")
    run = capture_graph(predictor, batch=batch)
    embeds = prompt(10, "cuda", batch=batch)
    with torch.no_grad():
        codes = run(embeds)
    assert torch.equal(codes, generate_codes(predictor, embeds))


@needs_cuda
def test_captured_graphs_of_two_sizes_both_stay_correct() -> None:
    predictor = tiny_predictor("cuda")
    one, two = capture_graph(predictor), capture_graph(predictor, batch=2)
    with torch.no_grad():
        single = one(prompt(11, "cuda"))
        pair = two(prompt(12, "cuda", batch=2))
    assert torch.equal(single, generate_codes(predictor, prompt(11, "cuda")))
    assert torch.equal(pair, generate_codes(predictor, prompt(12, "cuda", batch=2)))


@needs_cuda
def test_captured_graph_replays_fresh_codes_for_each_frame() -> None:
    predictor = tiny_predictor("cuda")
    run = capture_graph(predictor)
    with torch.no_grad():
        first = run(prompt(4, "cuda"))
        second = run(prompt(5, "cuda"))
    assert torch.equal(first, generate_codes(predictor, prompt(4, "cuda")))
    assert torch.equal(second, generate_codes(predictor, prompt(5, "cuda")))


@needs_cuda
def test_captured_graph_serves_a_predictor_as_wide_as_its_talker() -> None:
    width = TINY["hidden_size"]
    predictor = tiny_predictor("cuda", talker_hidden=width)
    run = capture_graph(predictor)
    embeds = prompt(6, "cuda", hidden=width)
    with torch.no_grad():
        codes = run(embeds)
    assert torch.equal(codes, generate_codes(predictor, embeds))
