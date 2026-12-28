# Batched synthesis: render a reply's sentences in one Qwen call

**Status: parked 2026-10-16** after step 2, by the user's decision.
Sentence-by-sentence playback went first; steps 3-4 resume only if synthesis
is the constraint again.

Branch `test/batching`, merged as parked (`4a4dfe7`). Parent:
[[plan-turn-latency-part-1]], elevate step "batch a reply's
sentences"; finding 3 of `docs/onprem-jarvis/findings-turn-latency.md`.

## Goal

Cut synthesis time for multi-sentence replies by rendering the sentences
together, without changing a single code (the voice must not change without
the user's ear).

## Steps

1. **Parity, graph off** (`scripts/check-batch-parity.py`). Done: 21 of 21
   batched renders identical to solo, mixed lengths and the runaway included.
2. **Predictor graph per batch size** (`install_predictor_graph(talker,
   batches=...)`). Done: parity 21 of 21 with the graph. Production captures
   only batch 1.
3. **Memory with Whisper resident.** Measure the worker's peak for batches of
   2-4 of long sentences, and pick the largest safe size. Not started.
4. **Wire batching into the worker**, then rerun `turn-driver.py --repeat 7`.
   Not started; confirm scope with the user first.

## Results so far (Qwen alone, RTX 2060 SUPER)

With the graph on both sides (`runs/batch-parity-graph-2026-10-16.md`):

| Batch | Batch s | Same sentences one by one, s | Peak GiB |
| --- | --- | --- | --- |
| 2 short | 1.89 | 2.76 | 4.25 |
| 3 mixed | 5.68 | 8.95 | 4.87 |
| 4 mixed | 5.81 | 7.39 | 5.14 |
| 4 long | 9.90 | 15.59 | 5.87 |
| runaway + short | 12.59 | 10.48 | 5.30 |

- Batching with the graph is 1.3-1.6x faster for a reply than one-by-one
  rendering, well short of the 3.8x measured without the graph: the graph
  already removed most of the idle time batching was filling.
- A runaway sentence holds its whole batch to its length, and the batch is
  slower than rendering the two separately.
- One recovered OOM (a 394 MB allocation) appeared in each run with Qwen
  alone. The resident worker sits at about 5.9 GB with Whisper, so step 3
  decides whether batch 4 fits at all.

## Decision log

- 2026-10-16: parked. With the graph on, batching gains 1.3-1.6x on a whole reply, is
  slower when a runaway is in the batch, may not fit beside Whisper, and finishes
  only when its longest sentence does, which works against playing sentence by
  sentence. The per-batch-size capture stays (production captures batch 1).

- 2026-10-16: graph off for the first parity run, so only batching varies.
- 2026-10-16: all-or-nothing capture; if any batch size fails, every size
  uses the original `generate` (same fallback as before, one warning).
