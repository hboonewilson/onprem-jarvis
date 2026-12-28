# TTS lifecycle and playback continuity

Investigation: 2026-10-21, main at `2dac088`. A snapshot of the code then,
not of the deployed service.

Since then: the worker renders whole sentences by default, the player waits
for the whole reply before playing, and `interrupt()` aborts synthesis after
the final text ([design](design-preservation-and-buffering.md)). Stages 6, 8
and 14 and the playback state diagram below describe the old bounded,
immediate-start behavior.

## Findings

The reported symptom is consistent with the implemented playback policy:
**start the first complete segment immediately, then wait if the next segment
is not ready when it ends.** There is no startup reserve, adaptive buffering,
or scheduled continuous audio timeline. Tests deliberately verify this behavior.
This establishes a mechanism, not the cause of a particular phone incident.

Three independent sources of audible gaps must be measured separately:

1. **Supply starvation:** generation, encoding or delivery misses the playback
   deadline. Character-based splitting reduces this risk but cannot guarantee
   audio duration or delivery deadlines.
2. **File transitions:** even an already queued segment is loaded into the
   audio element only after `ended`. Changing `src` and calling `play()` leaves
   browser loading/decoding/startup on the boundary. The size of this delay is
   not measured by the current fake-audio tests or gap logs.
3. **Silence and phrasing inside the files:** generated silence plus explicit
   padding remains audible even with perfect supply and playback scheduling.
   More units also mean more independently generated phrases and boundaries.

Agent latency adds startup wait today; it does not cause inter-segment supply
jitter, because synthesis begins only after the final agent answer.

## Vocabulary: four different things called a chunk

| Term | Meaning | Can the UI play it independently? |
| --- | --- | --- |
| Agent delta | An increment of written answer text | No; currently never sent directly to TTS |
| Renderer chunk / synthesis unit | Text grouping / one Qwen generation call | A unit becomes playable only after full generation and encoding |
| Audio segment | One complete Ogg/Opus file for one resident-worker unit | Yes, after all its transport bytes arrive |
| HTTP / WebSocket chunk | Arbitrary transport bytes; WS payloads are at most 32 KiB | No; reassembled into complete segments |

The browser does **not** play each 32 KiB transport chunk on arrival. Its
assembler releases only complete segments in global sequence order.

## Stage map

Paths below are relative to the repository root.

| Stage | Owner / implementation | Boundary and buffering behavior | Evidence currently available |
| --- | --- | --- | --- |
| 1. Agent request | `bridge/turn_steps.py`, `agent_openclaw.py`, gateway modules | Briefing and session select the run; agent events stream back | `agent_sent`, `first_delta` turn marks |
| 2. Written answer | `bridge/turn_reply.py:relay_reply` | `reply.delta` updates UI; `reply.final` completes text. Returns redacted final text to the turn sequencer | `reply_final` mark; gateway and relay tests |
| 3. TTS request | `bridge/turn_steps.py:_speak`, `turn_speech.py`, `speech_client.py` | After final text, POST full reply to `/v1/audio/speech/segments`; 404 falls back to one whole audio file | Traced request start/finish; fallback tests |
| 4. Speech preparation | `speech/api.py:_prepare`, `text_prep.py` | Validate voice; strip screen formatting, normalize dates, cap spoken text (default 400 characters). Full written answer remains available | `speech.text.prepared`, input/spoken lengths |
| 5. Worker queue | `speech/engine/resident.py`, `supervisor.py` | Stage files; acquire one supervisor lock for the whole request. STT and TTS share the worker. Resident worker holds GPU file lock for its lifetime | `speech.worker.request.started`, `queue_seconds` |
| 6. Unit planning | `speech_worker/models.py`, `units.py` | Reference splitters, pause assignment, then `bounded_units`: first target 60 chars, later ceiling 80, ratio 1.05. Word/minimum-fragment constraints can exceed targets | Unit policy tests; worker readiness diagnostics |
| 7. Model generation | `speech_worker/models.py:_render_unit`, `predictor.py` | Sequential complete-unit Qwen calls; FP32, greedy voice generation, graph-optimized predictor. No partial waveform emission to browser | Per-unit `render_seconds`, audio duration, capped flag |
| 8. Padding and encoding | `speech_worker/models.py:_encode` | Append explicit pause (0.12 s unit / 0.45 s chunk; none after last); write WAV and encode full Ogg/Opus before announcing unit | Aggregate `encode_seconds`; saved Ogg files |
| 9. Worker delivery | `speech_worker/serve.py`, `speech/engine/resident.py` | JSON-line segment event names an already written file. Service reads/removes it, calls segment callback; later units can keep rendering | `speech.segment.sent` with index, bytes, render/audio timings |
| 10. HTTP stream | `speech/segments.py`, `speech/api.py` | Thread callback to async queue. Route waits for first segment before returning response. One length-prefixed text+audio record per segment; zero text length terminates successful stream | Streaming and failure-path tests |
| 11. Bridge reconstruction | `bridge/speech_records.py`, `speech_client.py` | Arbitrary HTTP bytes buffered until an entire record exists. Yield complete `SpeechSegment`; absent end record is failure | Fragmented-record, truncated-stream tests |
| 12. Browser delivery | `bridge/turn_speech.py`, `channel.py`, `turn_audience.py` | Send caption, then 32 KiB binary payloads. Global `seq`, per-segment index and `segment_final`; empty `final` ends reply. Sends are awaited; audience fanout awaits sinks sequentially | `bridge.turn.segment.sent`, first `audio_sent`, `audio_complete` |
| 13. Browser assembly | `web/core/transport.js`, `wire.js`, `controller.js`, `player.js:SegmentAssembler` | Parse binary frames; reject stale turns/duplicates. Buffer sequence gaps; build Blob only on contiguous `segment_final` | Assembler and framing tests; chunk rejection logs |
| 14. Playback | `web/core/player.js:Player` | One tap-unlocked audio element; start first complete segment immediately at 1.25x. Queue Blobs; on `ended`, replace `src` and call `play()` for next. Empty queue waits | `web.player.segment.waited`, playback failure / reply-finished logs |
| 15. UI and completion | `web/core/state.js`, `voice.js`, `controller.js` | Captions follow player segment callback. `speaking` remains true through supply waits. Server turn can finish while browser still plays | State, controller, voice tests |

Python paths in the table are under `src/onprem_jarvis/`.

```mermaid
sequenceDiagram
    participant A as Agent / gateway
    participant B as Bridge
    participant S as Speech service
    participant W as Resident GPU worker
    participant U as Browser player
    A->>B: ReplyDelta (many)
    B->>U: reply.delta (text)
    A->>B: ReplyFinal
    B->>U: reply.final
    B->>S: POST final text to /speech/segments
    S->>S: Prepare spoken text; queue for worker
    S->>W: Synthesize request (JSON line + staged paths)
    loop Each bounded text unit
        W->>W: Full Qwen render; append pause; encode Ogg
        W->>S: Segment event (file now ready)
        S->>B: Length-prefixed text + complete Ogg record
        B->>U: reply.segment + ordered tts.chunk frames
        U->>U: Assemble whole segment; queue or play
        Note over W,U: Next unit renders while current audio plays
    end
    S->>B: Zero-length text end record
    B->>U: Empty final tts.chunk; server eventually idle
    U->>U: Drain queued audio; final ended event
```

## Playback state and completion boundaries

```mermaid
stateDiagram-v2
    [*] --> Collecting: beginTurn
    Collecting --> Playing: first complete segment
    Playing --> Playing: ended and next Blob already queued
    Playing --> Waiting: ended and no next Blob and stream open
    Waiting --> Playing: next complete segment
    Waiting --> Finished: stream ends with no more audio
    Playing --> Finished: ended and stream ended and queue empty
    Playing --> Blocked: play rejects
    Blocked --> Playing: user replay
    Collecting --> Stopped: stop / new turn
    Playing --> Stopped: stop / new turn
    Waiting --> Stopped: stop / new turn
```

These are analytical player states, not new UI states. `speaking` covers both
Playing and Waiting. A caption is selected before `play()` succeeds, so it
indicates the requested segment, not a measured audible boundary.

Four completion signals have different meanings:

- `reply.final`: written answer complete; synthesis has not started yet.
- HTTP end record: speech service successfully delivered its segment records.
- WebSocket final / bridge `audio_complete`: bridge finished sending audio;
  this is not a device playback acknowledgement.
- Final audio `ended` / `web.player.reply.finished`: browser exhausted reply.

On speech failure after some segments, the bridge sends audio end before the
error so the browser can finish what it received. Failure before any segment
preserves the written answer. New turns stop/discard old local playback;
worker cancellation is checked between units, not inside Qwen generation.
The controller's `interrupt()` then sent `turn.abort` only before `answered`
was true, so interrupting after the final text stopped local playback without
aborting synthesis.

## Continuity budget

For complete segment arrival times `A[i]`, audio durations `D[i]`, and rate `r`:

```text
start[0] = A[0]
end[i] = start[i] + D[i] / r
supply_gap[i+1] = max(0, A[i+1] - end[i])
start[i+1] = max(end[i], A[i+1])
```

`latency/playback.py:analyze_playback` implements this idealized model, keeping
queued audio between arrivals. Its `startup_buffer_s` is the minimum extra
startup delay that would remove supply gaps for an already measured sequence.
It is an offline result, not a buffer policy that predicts future segments.
At 1.25x, a 2.5-second file covers only 2 seconds of wall time.

The splitter estimates this budget with character counts; it does not receive
actual browser queue depth, measured audio durations, network jitter or phone
loading cost. The HTTP callback queue is unbounded, and the browser retains
Blobs for replay; neither is a time-based playback reserve. Sequential browser
fanout also creates a possible slow-sink delivery bottleneck, not yet measured.

## Evidence and limits

Local checks passed then (1,089 Python tests, 496 browser tests). Torch tests
did not run, so neither GPU generation nor phone output was validated.

Recomputed saved October 18 timing records with the current playback analyzer:

| Saved corpus | Rate | Calls with supply gaps >1 ms | Worst supply gap |
| --- | --- | --- | --- |
| Baseline, 21 calls | 1.0x | 6 | 5.148 s |
| Baseline, 21 calls | 1.25x | 6 | 5.797 s |
| Refined bounded units, 21 calls | 1.0x | 0 | 0 s |
| Refined bounded units, 21 calls | 1.25x | 0 | 0 s |
| Refined bounded units, 21 calls | 1.5x | 1 | 0.0077 s |

Inputs: `runs/layer3-{baseline,refined}-2026-10-18/results.jsonl` (git-ignored
local artifacts on the GPU host). These are service-client arrivals, not browser arrivals. They
corroborate the earlier report's fixed-corpus improvement but cannot establish
continuity for current production traffic. That report also measured up to
0.54 s silence in a refined sample despite zero modeled supply gaps.
See [the earlier measurements](speech-routing-layer3-2026-10-18.md).

Coverage map:

| Contract | Existing tests |
| --- | --- |
| Agent final before speech; text survives TTS failure | `tests/unit/bridge/test_turn_timeline.py`, `test_end_to_end.py` |
| Preparation and spoken cap | `tests/unit/speech/test_text_prep.py`, `test_api_segments.py` |
| Unit bounds, pauses, tiny opener, slow continuation | `tests/unit/speech_worker/test_units.py`, `test_bounded_units.py` |
| Segments delivered before later work finishes; cancellation and cleanup | `tests/unit/speech/engine/test_resident_segments.py`, `tests/unit/speech/test_segments.py` |
| Arbitrarily fragmented HTTP, truncation, fallback | `tests/unit/bridge/test_speech_client_segments.py` |
| Caption/audio ordering and partial-failure end | `tests/unit/bridge/test_turn_speech.py`, `test_channel.py` |
| Complete-only assembly; reorder, duplicate, stale turn | `tests/unit/web/core/player.test.mjs` |
| Supply gap logging; playback starts without reserve | `player.test.mjs`: `player_gapBetweenSegments_isLoggedWithItsLength`, `player_firstSegment_playsBeforeTheRestArrive` |
| Unlock, replay, reusable element, rate | `tests/unit/web/core/player_output.test.mjs` |
| Uneven arrivals and cumulative required reserve | `tests/unit/latency/test_playback.py` |

## Still open

- Browser-side boundary timing (receipt, play request, `playing`, `ended`, on
  one monotonic clock) has not been added; the bridge's
  [startup shadow](design-tts-startup-shadow.md) is server-side only.
- `web.player.playback.started` still logs before `play()` succeeds.
- Gaps between already-queued files, and pauses encoded inside renders, are
  still unmeasured on a real phone.

Probes: `scripts/speech-investigate.py` captures service segment
arrivals/durations; `scripts/turn-driver.py` and `scripts/turn-report.py`
measure the agent/bridge route.
