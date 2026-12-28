"""Qwen's code predictor as one CUDA graph, replayed once per 12 Hz frame.

For every frame the talker calls `code_predictor.generate()`: a 2-token
prefill then 14 one-token steps, greedy, to fill the 15 remaining codebooks.
That nested generate was 68% of each frame's time, mostly per-step Python and
kernel-launch overhead with the GPU idle (`docs/onprem-jarvis/
findings-turn-latency.md`, finding 3). Every frame has the same shapes, so:

- `GreedyPredictor` runs the same `forward` calls as greedy generate, on a
  `StaticPredictorCache` that hands attention exactly the lengths
  `DynamicCache` would, so the arithmetic, and the codes, are unchanged;
- `capture_graph` records that loop once as a CUDA graph, for one batch size;
- `install_predictor_graph` captures each batch size asked for and puts them
  in place of the loaded model's `generate`, keeping the original for any
  call they cannot serve.

A batch of sentences needs no mask here: the talker pads its own input, but
every predictor frame is exactly two positions for every sentence.

Imports torch, so it runs only under the voice-models interpreter; its tests
are in `tests/worker_torch/`. Plan: `docs/plans/completed/plan-predictor-cuda-graph.md`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import torch
from transformers.cache_utils import Cache

logger = logging.getLogger(__name__)

#: The talker's prompt to the predictor: its hidden state, then codebook 0's embedding.
PROMPT_TOKENS: Final = 2
#: What HF builds for one unpadded sequence under sdpa: no mask, causal by shape.
_NO_MASK: Final = {"full_attention": None}
#: Eager runs before capture, so lazy CUDA setup (cuBLAS handles) happens outside it.
_WARMUP_RUNS: Final = 3

Codes = Callable[[torch.Tensor], torch.Tensor]


class StaticPredictorCache(Cache):
    """K/V for one frame in preallocated buffers, returned at exactly the length filled.

    `DynamicCache` returns everything cached so far by concatenating; this
    returns a view of the same length over fixed memory, which a CUDA graph
    needs.

    Args:
        layers: Decoder layers.
        kv_heads: Key/value heads per layer.
        head_dim: Size of each head.
        length: Positions in one frame (prompt plus generated codes).
        device: Where the buffers live.
        dtype: The model's dtype.
        batch: Sentences rendered together.
    """

    def __init__(
        self,
        *,
        layers: int,
        kv_heads: int,
        head_dim: int,
        length: int,
        device: torch.device | str,
        dtype: torch.dtype,
        batch: int = 1,
    ) -> None:
        super().__init__(layers=[])
        shape = (layers, batch, kv_heads, length, head_dim)
        self._keys = torch.zeros(shape, device=device, dtype=dtype)
        self._values = torch.zeros(shape, device=device, dtype=dtype)
        self._length = length
        self._filled = [0] * layers

    def reset(self) -> None:
        """Forget the last frame; the next update starts at position 0."""
        self._filled = [0] * len(self._filled)

    def update(
        self,
        key_states: torch.Tensor,
        value_states: torch.Tensor,
        layer_idx: int,
        cache_kwargs: dict[str, Any] | None = None,  # noqa: ARG002 - Cache.update contract
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Append this step's K/V for `layer_idx`; return all of that layer's so far.

        Raises:
            ValueError: The frame is longer than the cache was sized for.
        """
        start = self._filled[layer_idx]
        end = start + key_states.shape[-2]
        if end > self._length:
            raise ValueError(
                f"The predictor cache holds {self._length} positions but layer {layer_idx} "
                f"needs {end}; size it from the model's num_code_groups."
            )
        self._keys[layer_idx, :, :, start:end].copy_(key_states)
        self._values[layer_idx, :, :, start:end].copy_(value_states)
        self._filled[layer_idx] = end
        return self._keys[layer_idx, :, :, :end], self._values[layer_idx, :, :, :end]

    def get_seq_length(self, layer_idx: int | None = 0) -> int:
        """Positions cached for `layer_idx` in this frame."""
        return self._filled[layer_idx or 0]


class GreedyPredictor:
    """The predictor's greedy `generate()` as a fixed-shape loop over the same `forward`.

    Args:
        predictor: Qwen's `code_predictor` module.
        cache: Sized for one frame (`PROMPT_TOKENS` plus `steps`).
        steps: Codes to generate per frame (num_code_groups - 1).
    """

    def __init__(self, predictor: Any, cache: StaticPredictorCache, steps: int) -> None:
        self._predictor = predictor
        self._cache = cache
        self._steps = steps
        device = next(predictor.parameters()).device
        self._positions = torch.arange(PROMPT_TOKENS + steps, device=device)

    @classmethod
    def for_predictor(cls, predictor: Any, batch: int = 1) -> GreedyPredictor:
        """A loop for `batch` sentences, with a cache sized from `predictor`'s own config."""
        config = predictor.config
        steps = config.num_code_groups - 1
        weight = next(predictor.parameters())
        cache = StaticPredictorCache(
            layers=config.num_hidden_layers,
            kv_heads=config.num_key_value_heads,
            head_dim=config.head_dim,
            length=PROMPT_TOKENS + steps,
            device=weight.device,
            dtype=weight.dtype,
            batch=batch,
        )
        return cls(predictor, cache, steps)

    def run(self, prompt: torch.Tensor) -> torch.Tensor:
        """The frame's codes, [batch, steps], for the talker's `prompt`, [batch, 2, hidden]."""
        self._cache.reset()
        token = self._pick(inputs_embeds=prompt, cache_position=self._positions[:PROMPT_TOKENS])
        codes = [token]
        for step in range(1, self._steps):
            position = PROMPT_TOKENS + step - 1
            token = self._pick(
                input_ids=token,
                generation_steps=step,
                cache_position=self._positions[position : position + 1],
            )
            codes.append(token)
        return torch.cat(codes, dim=-1)

    def _pick(self, **inputs: Any) -> torch.Tensor:
        output = self._predictor(
            **inputs, past_key_values=self._cache, attention_mask=_NO_MASK, use_cache=True
        )
        # As greedy generate: the last position's logits in fp32, then argmax.
        return output.logits[:, -1, :].float().argmax(dim=-1, keepdim=True)


class GraphedPredictor:
    """A `GreedyPredictor` captured once as a CUDA graph, replayed per frame.

    Args:
        loop: The loop to capture; its cache and modules must stay alive.
        prompt_shape: The talker's prompt shape, [batch, 2, hidden].
        device: The CUDA device.
        dtype: The prompt's dtype.
    """

    def __init__(
        self, loop: GreedyPredictor, prompt_shape: tuple[int, ...], device: Any, dtype: Any
    ) -> None:
        # The graph replays into the loop's cache buffers by address: they must outlive it.
        self._loop = loop
        self._prompt = torch.zeros(prompt_shape, device=device, dtype=dtype)
        side = torch.cuda.Stream(device)
        side.wait_stream(torch.cuda.current_stream(device))
        with torch.no_grad(), torch.cuda.stream(side):
            for _ in range(_WARMUP_RUNS):
                loop.run(self._prompt)
        torch.cuda.current_stream(device).wait_stream(side)
        self._graph = torch.cuda.CUDAGraph()
        with torch.no_grad(), torch.cuda.graph(self._graph):
            self._codes = loop.run(self._prompt)

    def run(self, prompt: torch.Tensor) -> torch.Tensor:
        """The frame's codes for `prompt`; a fresh tensor, not the graph's buffer."""
        self._prompt.copy_(prompt)
        self._graph.replay()
        return self._codes.clone()


def capture_graph(predictor: Any, batch: int = 1) -> Codes:
    """Capture `predictor`'s greedy frame for `batch` sentences; returns prompt -> codes."""
    weight = next(predictor.parameters())
    # The prompt is in the talker's width, which the codec embeddings share.
    hidden = predictor.get_input_embeddings()[0].embedding_dim
    loop = GreedyPredictor.for_predictor(predictor, batch=batch)
    graphed = GraphedPredictor(loop, (batch, PROMPT_TOKENS, hidden), weight.device, weight.dtype)
    return graphed.run


@dataclass(frozen=True)
class PredictorResult:
    """The one field of generate's output the talker reads."""

    sequences: torch.Tensor


class FastPredictorGenerate:
    """Stands in for `code_predictor.generate`: greedy frames from `codes`, else the original.

    Args:
        codes: Batch size -> (prompt -> codes for one greedy frame); other sizes
            go to `original`.
        original: The predictor's own `generate`.
        steps: Codes per frame; other lengths go to `original`.
    """

    def __init__(
        self, codes: Mapping[int, Codes], original: Callable[..., Any], *, steps: int
    ) -> None:
        self._codes = codes
        self._original = original
        self._steps = steps

    def __call__(
        self, *, inputs_embeds: torch.Tensor, max_new_tokens: int, do_sample: bool, **kwargs: Any
    ) -> Any:
        """Serve a greedy frame of a captured batch size; pass anything else through unchanged."""
        codes = self._codes.get(inputs_embeds.shape[0])
        if do_sample or max_new_tokens != self._steps or codes is None:
            return self._original(
                inputs_embeds=inputs_embeds,
                max_new_tokens=max_new_tokens,
                do_sample=do_sample,
                **kwargs,
            )
        return PredictorResult(sequences=codes(inputs_embeds))


def install_predictor_graph(
    talker: Any,
    *,
    batches: Sequence[int] = (1,),
    capture: Callable[[Any, int], Codes] = capture_graph,
) -> dict[str, float]:
    """Replace `talker.code_predictor.generate` with a graph per batch size.

    If any capture fails the original `generate` stays for every size and a
    warning is logged: synthesis keeps working at the old speed (decided in the
    plan).

    Returns:
        Diagnostics for the worker's `ready` line: `predictor_graph` 1 or 0,
        and when it succeeded the largest batch captured and the capture time.
    """
    predictor = talker.code_predictor
    started = time.perf_counter()
    try:
        codes = {size: capture(predictor, size) for size in batches}
    except Exception as error:  # any capture failure means: keep the original path
        logger.warning(
            "speech_worker.predictor.capture_failed",
            exc_info=True,
            extra={"error_type": type(error).__name__},
        )
        return {"predictor_graph": 0.0}
    steps = predictor.config.num_code_groups - 1
    predictor.generate = FastPredictorGenerate(codes, predictor.generate, steps=steps)
    return {
        "predictor_graph": 1.0,
        "predictor_graph_max_batch": float(max(batches)),
        "predictor_capture_seconds": time.perf_counter() - started,
    }
