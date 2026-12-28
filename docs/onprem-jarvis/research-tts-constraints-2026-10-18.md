# TTS speed through The Goal

Date: 2026-10-18. Research and live validation; no runtime or synthesis
changes. **Since then:** the recommendation was carried out as the speech
routing layers (`docs/plans/completed/plan-speech-routing-optimization.md`);
bounded units replaced the ramp described below.

## Conclusion

The remaining speech problem is how long the listener waits for a useful,
*continuous* reply. Qwen's speed contributes, but two barriers also wait: the
bridge waits for the complete agent reply before starting speech, and the
worker waits for a complete synthesis unit before releasing audio.

Live validation (24/24 turns; voice first output p50/p90 4.15/6.58 s) found
every medium reply had a playback gap, up to 2.58 s, and first-sentence
overlap of only a few hundred milliseconds at the median
(`live-tts-validation-2026-10-18.md`). **Fix continuous supply between units
first, then remeasure; pipelining and Talker acceleration come after.**

## Goal and evidence

The listener-facing goal: begin a useful answer promptly and sustain
intelligible speech with the existing voice. Report send-to-audible-start
p50/p90, gap frequency and duration, completion time, failures and
truncation. Render seconds per audio second is a diagnostic, not the goal.

| Recorded voice result | Original | Predictor graph | Sentence playback |
| ---: | ---: | ---: | ---: |
| Time to first audio p50 | 10.12 s | 7.57 s | 8.09 s |
| Time to first audio p90 | 17.33 s | 11.19 s | 9.48 s |
| Speech to first output p50 | 7.49 s | 3.88 s | 3.91 s |

The spoken cap grew from 200 to 400 characters between runs and agent
latency drifted, so these are observations, not controlled effects. In the
median voice turn (8.094 s), STT was 0.267 s, the agent 3.911 s, first-unit
speech 3.915 s. Agent changes are out of scope (user).

## What the code established (2026-10-18)

1. Models are resident; repeated loading is solved.
2. The turn awaits the agent before speaking: streamed text does not feed
   synthesis. Pipelining was planned, not built (now parked).
3. The worker renders a whole unit, then encodes and emits it. HTTP sentence
   streaming is not incremental waveform generation.
4. `ramp_units` sized units by characters: a heuristic, not an audio-time
   bound. Text with no clause could stay long.
5. Cancellation is checked between units, so an abandoned long unit holds the
   worker until it finishes.

## Where model time goes

The predictor graph cut the code predictor from ~66 to ~21 ms per frame; the
Talker is now ~25 ms. Rendering is 0.60-0.62 s per audio second against 0.8 s
of playback at 1.25×, leaving ~0.2 s of slack per second for an equal-length
next unit. Uneven units, stalls and contention eat that margin. Do not reuse
the pre-graph 2.9× headroom estimate.

Batching stays parked: 1.3-1.6× with the graph, slower with a runaway in the
batch, and it delays the first short unit behind the longest. Runaways remain
a separate tail risk: the minimum ceiling of 192 codec tokens is about 16 s of
audio at 12 Hz.

## Upstream research and hardware fit

- **Qwen streaming:** Qwen advertises first-packet latency as low as 97 ms.
  That is not a measured promise for this FP32 RTX 2060 SUPER path, and the
  worker returns whole-unit audio
  ([Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)).
- **CUDA graphs** cut CPU launch overhead, which supports the predictor
  approach. A Talker cache that grows across frames makes capture harder;
  parity and memory checks stay necessary
  ([PyTorch](https://pytorch.org/blog/accelerating-pytorch-with-cuda-graphs/)).
- **FlashAttention-2** targets Ampere and newer with FP16/BF16; this card is
  Turing and Qwen runs FP32 here. Not a configuration win
  ([flash-attention](https://github.com/Dao-AILab/flash-attention#nvidia-cuda-support)).

## Limits

Phone upload, playback start and audible gaps need phone observations; the
harness measures first output and simulates consumption. A read-only GPU
snapshot showed 7038/8192 MiB used, so memory-heavy experiments need measured
headroom.
