# Sentence-by-sentence playback

Status: **done** (2026-10-16), merged. Parent:
[[plan-turn-latency-part-1]]. Replaced the parked
[[plan-batched-synthesis]]. Unit sizes later changed: first by
the ramp ([[plan-context-tray]]), then by bounded units
(`plan-speech-routing-optimization.md`).

## Goal

The phone heard nothing until every sentence was rendered and encoded. Stream
each synthesis unit as soon as it renders, so time to first audio stops
growing with reply length. The voice does not change: same units, budgets,
greedy call and encoder; only *when* each unit leaves the GPU host.

## What shipped

| Layer | Change |
| --- | --- |
| Worker | `synthesize` with segments on encodes each unit to its own Ogg/Opus file, with the 0.12 s pause on every unit but the last, and sends a `segment` event per file |
| Resident engine | `synthesize_segments` yields each segment as it arrives |
| Speech HTTP API | `POST /v1/audio/speech/segments`, same body and errors as `/v1/audio/speech`, streamed as length-prefixed records (`docs/design/design-speech-http-api.md`) |
| Bridge | Forwards each segment as it arrives. A TTS failure after a segment ends the audio, not the turn |
| Protocol v3 | Audio header gains `segment` and `segment_final`; `final` still ends the turn's audio |
| Web player | Plays segments in order through the one unlocked audio element |

The cold engine yields its single file as one segment.

## Result (2026-10-16)

42/42 turns. The spoken cap rose from 200 to 400 characters between runs, so
compare by prompt:

| Prompt | Audio KB, baseline / graph / segments | Text → first audio p50 | TTFA p50 |
| --- | --- | --- | --- |
| short | 8 / 8 / 8 | 2.7 / 1.4 / 1.4 s | 4.8 / 3.9 / 4.6 s |
| medium | 48 / 48 / 75 | 14.6 / 7.5 / 5.0 s | 17.0 / 10.5 / 8.7 s |
| long | 25 / 24 / 80 | 7.5 / 3.9 / 3.9 s | 10.3 / 7.2 / 7.9 s |

Rendering a whole reply would take 11.6 s p50; the first segment arrives
3.9 s after the text.

## Decision log

- New routes and methods beside the existing ones, so the OpenAI-shaped
  `/v1/audio/speech` keeps its single-file contract.
- **One Ogg file per segment, not one chained Ogg:** browsers play chained Ogg
  unreliably, and Web Audio cannot keep pitch at 1.25×.
- Synthesis still starts at `reply.final`; overlapping it with the agent was
  left for later ([[plan-pipelined-synthesis]], parked).

## Gotchas

- A long unit after a short one can take longer to render than the short one
  plays. The player logs each wait as `web.player.segment.waited`; the user
  heard a 3.06 s gap. Bounded units later removed the reproduced gaps.
- Each segment is started from the previous one's `ended` handler on the
  already-unlocked element; iOS accepts that.
