# Plan: turn latency, part 2

Status: **done** (2026-10-18). Round 2 is measured and every candidate is
resolved: the agent-side ones were dropped by the user, pipelining went to
[[plan-pipelined-synthesis]] (now parked), and the smaller first
unit and gap fixes shipped as bounded units
(`docs/plans/completed/plan-speech-routing-optimization.md`). The Talker CUDA
graph is still unplanned. Part 1: [[plan-turn-latency-part-1]],
whose rule and metric apply unchanged.

## What changed since part 1

| Date | Change | Voice |
| --- | --- | --- |
| 2026-10-15 | Code predictor as a CUDA graph ([[plan-predictor-cuda-graph]]) | identical codes and PCM |
| 2026-10-15 | Spoken cap 200 → 400 characters, split on whole sentences | about 2-3× more audio per medium/long reply |
| 2026-10-16 | Sentence-by-sentence playback ([[plan-sentence-playback]]) | identical PCM per unit |
| 2026-10-16 | Batching tried and parked ([[plan-batched-synthesis]]) | — |

**Stage 5 changed meaning.** It now ends when the *first* unit arrives; the
rest of the reply renders while the first units play.

## Round 2 (2026-10-16)

Same driver, prompts and repeats as part 1: 42 turns, all ok. Each cell is
baseline → graph → sentence playback, voice turns, ms.

| Stage | p50 | p90 |
| --- | --- | --- |
| 2 transcribe | 263 → 267 → 267 | 273 → 275 → 272 |
| 3 agent, to first token | 1730 → 2226 → **2703** | 2961 → 3147 → **3836** |
| 4 agent, rest of reply | 611 → 540 → 734 | 790 → 634 → 1044 |
| **5 speech, to first audio** | 7493 → 3878 → **3906** | 14389 → 7602 → **5030** |
| **TTFA** | 10121 → 7566 → **8094** | 17325 → 11194 → **9484** |
| Time to text | 2732 → 3035 → 3869 | 3836 → 3827 → 4905 |

Text turns moved the same way (TTFA p50 10959 → 6984 → 7426 ms). Speech is
about 2× faster per second of audio and no longer grows with reply length.
The p90 improved most, while speaking 2-3× more audio.

The median voice turn, 8.1 s:

```mermaid
pie showData
    title Median voice turn, 8094 ms
    "Transcribe" : 267
    "Agent, first token" : 2867
    "Agent, rest of reply" : 1044
    "Speech, first unit" : 3915
```

The agent (~3.9 s) and speech to the first unit (~3.9 s) are tied, together
97% of TTFA.

## Findings

- **A: the agent got slower every run** (first token p50 1.73 → 2.23 →
  2.70 s). Unverified hypothesis: the driver and the phone share one OpenClaw
  session, so its history grows with every run.
- **B: speech waits on one unit, not the reply.** Then up to 220 characters;
  bounded units have since cut that (see the speech-routing plan).
- **C: gaps between units depend on the reply.** Playback at 1.25× uses 0.8 s
  per audio second and rendering 0.62 s, so a next unit more than ~1.3× the
  current one leaves a gap. The user heard a 3.06 s gap on the phone.

## Decision log

- 2026-10-17: **Agent-side candidates dropped, not deferred** (user). The agent
  is a cloud model behind OpenClaw, as Telegram's is, and not ours to make
  faster. Finding A remains measurement hygiene: give the driver its own
  session before trusting comparisons.
- 2026-10-17: Pipelining taken as its own plan.
