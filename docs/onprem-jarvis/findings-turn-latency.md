# Turn latency: findings of the investigation

Date: 2026-10-15. Host: the GPU host (RTX 2060 SUPER, 8 GB). Branch:
`measure/turn-latency`. The plan this reports on is
[[plan-turn-latency-part-1]].

**Since then:** the code predictor graph (update below), sentence-by-sentence
playback, and bounded units changed every number here. Round 2 is in
[[plan-turn-latency-part-2]]; the latest speech measurements are
in `speech-routing-layer3-2026-10-18.md`. Read this as the baseline.

## In one paragraph

A Jarvis voice turn usually takes about **10 s** from the send tap to hearing
the reply, and about **17 s** for a bad turn (1 in 10). **Speech synthesis is
the bottleneck.** Qwen turning the reply text into audio is about 70% of that
wait, and it grows with the length of the reply.

The agent comes a distant second, at about 1.8 s. Everything else together is
under half a second.

Synthesis is slow because of overhead, not because the GPU is full. The GPU
is busy only a third of the time, most of each step goes to a small model
called 15 times in a row, and four sentences render in about the time of one.
So the bottleneck has real room to be widened before any new hardware.

## How it was investigated

The work follows the Theory of Constraints (Goldratt, *The Goal*): measure the
whole chain, name the one stage that limits it, and improve only that stage.
Nothing was optimized during this investigation. The only changes were
logging and measurement tools:

| Tool | What it does |
| --- | --- |
| `bridge.turn.timeline` log | One line per turn, with the millisecond each stage ended at, joined by turn id |
| Speech diagnostics | Queue wait, render time, encode time, slowest sentence, and a count of Qwen runaways |
| `web.app.recording.stop_tapped` | The phone reports the send tap, so phone turns can be measured from the true start |
| `scripts/turn-driver.py` | Plays fixed voice and text turns through the real bridge over the tailnet, as the phone does |
| `scripts/turn-report.py` | Builds a p50/p90 table per stage from the logs, and the critical path of the median turn |
| `scripts/profile-synthesis.py` | Times Qwen's internals: each generation step, GPU busy time, batching |

**p50** is the typical turn (the median). **p90** is a bad turn: only 1 in
10 is slower.

## Finding 1: synthesis is the constraint

**The run:**
- 42 turns, all successful.
- Three prompts asking for short, medium and long answers.
- Each prompt as a voice turn and as a text turn, 7 times.
- Through the real bridge to the real agent.

| Stage | Voice p50 | Voice p90 | Text p50 | Text p90 |
| --- | --- | --- | --- | --- |
| Transcribe (Whisper) | 0.26 s | 0.27 s | — | — |
| Agent, until its first word | 1.7 s | 3.0 s | 1.8 s | 3.1 s |
| Agent, rest of the reply | 0.6 s | 0.8 s | 0.6 s | 0.7 s |
| **Synthesis (Qwen)** | **7.5 s** | **14.4 s** | **7.5 s** | **14.8 s** |
| Send audio to the client | ~0 | ~0 | ~0 | ~0 |
| **Time to first audio** | **10.1 s** | **17.3 s** | **11.0 s** | **17.2 s** |
| Time to text on screen | 2.7 s | 3.8 s | 2.5 s | 3.5 s |

The median voice turn, stage by stage (one real turn, so its stages differ
from the per-stage medians above):

```mermaid
pie showData
    title Median voice turn, 10121 ms
    "Transcribe" : 266
    "Agent, first word" : 3531
    "Agent, rest" : 745
    "Synthesis" : 5578
```

Inside synthesis:
- Waiting for the GPU took 0 ms.
- Opus encoding took about 0.1 s.
- The rest is Qwen generating audio.

## Finding 2: the wait grows with the length of the reply

Qwen takes **1.21 s to render each second of speech** (p90 1.27). So the time
to first audio follows the reply's length almost directly:

| Reply | Spoken audio | Time to first audio (p50) |
| --- | --- | --- |
| 31 characters | 2.2 s | 4.8 s |
| 96 characters | 6.2 s | 10.2 s |
| 189 characters | 12.1 s | 17.0 s |

Two consequences:
- **Playback waits for the whole reply.** Audio starts only after every
  sentence is rendered.
- **The reply is readable long before it is audible.** The text is on screen
  at about 2.6 s, so for 70-75% of the wait the answer is already there but
  silent.

## Finding 3: the synthesis pipe is not full

`scripts/profile-synthesis.py` loaded Qwen exactly as the speech worker does
(FP32, greedy) and timed it. Qwen produces audio in frames of 1/12 s, and each
frame costs about **97 ms**:

| Part of a frame | Time | Share |
| --- | --- | --- |
| Main model (28 layers, one step) | 24 ms | 25% |
| **Code predictor: a 5-layer model run 15 times in a row, inside a nested `generate()` call** | **66 ms** | **68%** |
| Turning codes into sound | ~2 ms | 2% |

- **The GPU is busy only 34% of the time.** For one sentence it did 2.67 s of
  real work in 7.78 s.
- **It made about 510,000 tiny GPU calls for 84 frames.** Each does about
  5 µs of work. The cost of issuing a call from Python outweighs the work it
  does.
- **The ceiling:** with the overhead gone and only the GPU's real work left,
  synthesis would be about **2.9× faster**.

**Batching is almost free:**

| Sentences in one call | Time | Audio produced | Audio per second of work | Peak memory |
| --- | --- | --- | --- | --- |
| 1 | 9.8 s | 6.6 s | 0.68 | 4.3 GiB |
| 2 | 10.7 s | 13.3 s | 1.25 | 4.6 GiB |
| 4 | 10.4 s | 26.6 s | 2.56 | 5.1 GiB |

Four sentences cost about the same time as one: **3.8× the throughput.**

## Finding 4: Qwen runaways are a known tail risk

On some ordinary sentences Qwen keeps generating until it hits its length
limit. "The review was October 15, 2026." takes 18 s instead of about 4 s,
every time, because decoding is deterministic.

- **None occurred in the 42-turn run.** Each prompt's synthesis p50 and p90
  were within about 10%.
- **A runaway adds about 11 s** to a turn, so it belongs in the p90.
- **The counter needed a fix.** It missed the known runaway on its first live
  test, because its threshold was too strict. It now counts a sentence that
  uses 90% of its budget; normal speech uses about 40%. It was verified live
  on both a runaway and a normal sentence.

Details are in `docs/tech-debt.md`.

## Finding 5: the rest of the chain is small

- **Whisper:** 0.26 s, steady.
- **Sending audio:** about 1 ms.
- **The agent:** 1.7-1.8 s typical and about 3 s at p90. It is the second
  largest stage. Optimizing it now would be a local optimization, but it
  becomes relevant once synthesis shrinks.

## What was not measured

- **Phone upload and phone playback start.** The driver runs on the GPU host, so
  these two stages are not in the table. The phone now reports both moments
  to the bridge, and `scripts/turn-report.py --since "<time>"` adds them after
  a few turns from the phone. Neither is likely to come near 7 s.
- **Whether a batched sentence sounds identical** to the same sentence
  rendered alone. Padding inside a batch can change the output. The voice
  must not change, so batching needs the parity check before use.

## What this points to, in TOC order

These are options, not decisions.

| Step | Option | Expected effect | Risk to the voice |
| --- | --- | --- | --- |
| Exploit | Speak a shorter version of long replies (full text stays on screen) | Directly proportional: half the audio is about half the wait | None, but it is a product choice |
| Exploit | Tighter per-sentence length cap | A runaway costs ~4 s instead of ~15 s | None for normal speech |
| Exploit | Skip synthesis when the voice is muted | Frees the GPU; little effect on time to first audio today | None |
| Subordinate | Render and play sentence by sentence; start rendering while the agent is still writing | First audio after one sentence: roughly 3-5 s instead of 10 s | None |
| Elevate | Remove per-step overhead (CUDA graphs or `torch.compile` on the code predictor) | Up to ~2.9× faster synthesis | Must pass the parity check |
| Elevate | Batch a reply's sentences | Whole reply in about the time of its longest sentence | Must pass the parity check |
| Elevate | New GPU or a different TTS model | Large | A new model changes the voice |

Taken since: the CUDA graph and sentence-by-sentence playback shipped;
batching was parked; the agent side was ruled out of scope.

After any of these, measure again with the same driver. Once synthesis shrinks
enough, the agent's ~2 s is likely to become the next constraint.

## Update: code predictor CUDA graph (2026-10-15)

The first elevate step is done ([[plan-predictor-cuda-graph]]). The
code predictor's nested `generate()` is now one CUDA graph replayed per frame.
The parity check passed: codes and waveforms are identical, so the voice did
not change.

| Measure | Before | After |
| --- | --- | --- |
| Render time per second of speech | 1.21 s | 0.62 s |
| GPU busy | 34% | 64% |
| Synthesis p50 / p90 (voice) | 7.5 / 14.4 s | 3.9 / 7.6 s |
| Time to first audio p50 / p90 (voice) | 10.1 / 17.3 s | 7.6 / 11.2 s |
| Time to first audio p50 / p90 (text) | 11.0 / 17.2 s | 7.0 / 11.5 s |

Synthesis is still the constraint (about half the wait); inside it, the
28-layer talker is now the larger part of each frame.

## Files

| Kind | Where |
| --- | --- |
| Plan | [[plan-turn-latency-part-1]] |
| Measurement code | `src/onprem_jarvis/latency/`, `scripts/turn-driver.py`, `scripts/turn-report.py`, `scripts/profile-synthesis.py` |
| Raw results (not in git) | `runs/baseline-2026-10-15.{jsonl,md}`, `runs/profile-synthesis-2026-10-15.md` |
| Rerun the baseline | `.venv/bin/python scripts/turn-driver.py --repeat 7 --out runs/X.jsonl`, then `scripts/turn-report.py --driver runs/X.jsonl` |
