# Pipelined synthesis — start speaking before the agent stops writing

Status: **parked** (2026-10-18), never started. Its own step 1 said to stop if
the agent keeps writing much less than ~1 s after its first sentence. The live
validation measured that headroom at **0.28 s** (medium) and **0.40 s** (long)
at the median, max ~0.77 s, and none for short replies
(`docs/onprem-jarvis/live-tts-validation-2026-10-18.md`). Reopen only if a
fresh measurement shows material headroom. Parent:
[[plan-turn-latency-part-2]].

## Why

Nothing reaches the speech service until `reply.final`, so the GPU idles
while the agent streams. Sending the first sentence as soon as it is written
overlaps the two:

```mermaid
flowchart LR
    Agent["agent streaming"] --> Sentence["sentence 1 complete"]
    Sentence --> Synth["synthesize"] --> Audio["audio starts here"]
    Agent -.->|"continues"| Done["agent done"]
```

The gain is at most how long the agent keeps writing after its first
sentence. The user ruled the agent's own speed out of scope (2026-10-17).

## The invariant this touches

`turn_steps.py`'s docstring says *"`reply.final` is always sent before
synthesis starts"*. That conflates **the guarantee** (a TTS failure still
delivers the complete written answer) with **the ordering** that enforces it
for free. This plan keeps the guarantee and gives up the ordering, so it has
to hold the guarantee deliberately, each point a test:

1. The delta relay keeps running whatever synthesis does.
2. `reply.final` is sent when the agent's stream ends, on every path,
   including after synthesis has failed.
3. A synthesis failure part-way plays what it has (`tts_failed`), now
   reachable while the agent is still writing.
4. A new turn aborts both: the agent run *and* the open segment stream.

## What must not change

- **The voice.** Sentence 1 sent alone must give the same units and PCM as
  today. Check by parity, not assumption.
- **The spoken-length cap.** `MAX_SPOKEN_CHARS` (400) is applied per request
  by `text_prep._cap`; two requests per reply would allow 800. Carry the
  budget across a reply's requests.
- **Cancellation**, through `is_disconnected` on the segment stream.
- **Captions**: each segment's text, in order, no gaps or repeats.

## Design sketch

Two requests per reply, not a streaming request body: sentence 1 as its own
`/v1/audio/speech/segments` call, the remainder as a second.

| Layer | Change |
| --- | --- |
| `turn_reply.relay_reply` | Also yields each completed sentence, with a boundary detector tolerant of deltas split mid-sentence |
| `turn_steps.py` | Synthesis starts on the first sentence, as a task the relay does not await |
| `turn_speech.speak_reply` | One segment counter and caption order across both requests |
| Speech service, `speech_client` | Unchanged |
| `web/` | Must tolerate audio before `reply.final`; verify |

Risks: prosody shifts if unit boundaries move (bounded units now cut first
sentences, so check against them); a second GPU request per turn adds
contention with the Pi's bridge; the stream redactor holds back the last word
until `reply.final`.

## Decision log

- 2026-10-17: Scoped to the speech side only (user).
- 2026-10-17: Keep the guarantee, drop the ordering, as four tested
  invariants.
- 2026-10-17: Two requests, not a streaming request body: no new speech route.
- 2026-10-18: Parked. Measured headroom is a few hundred milliseconds, and
  the research put continuity (bounded units) first.
