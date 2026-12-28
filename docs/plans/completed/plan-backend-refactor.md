# Plan: backend refactor against AGENTS.md

Status: **done** (2026-10-21). All 12 phases on `refactor/backend-cleanup`,
merged to main (`c487c52`, then `2dac088`). The live speech round trip after
phases 7-11 is not recorded here.

## Goal

Cleaner OOP in `src/onprem_jarvis/`, measured against AGENTS.md §3-§5: injected
collaborators, one reason to change per class, typed data past the boundary,
no duplicated logic. **Behavior unchanged**: wire protocol, voice, log event
names and `.env` variables all stay.

## What shipped

| # | Phase | Result |
| --- | --- | --- |
| 1 | Agent seam | Backends list skills as `SkillInfo`; OpenClaw's `skills.status` filter and `$name` rule live in `agent_openclaw`; `AgentRequest` refuses blank text; `OpenClawSettings` set only for `AGENT_BACKEND=openclaw`; a factory table picks the backend (now `agent_factory.py`); `config.py` imports nothing from the bridge |
| 2 | Session dispatch | `BrowserSession` dispatches through a handler table keyed by message class; `SessionLiveness` owns heartbeat and ready recheck; liveness, `ClientLogRelay` and `FilesFollower` injected |
| 3 | Turn wiring | `TurnProgress` per turn; `app` builds and injects `TurnSteps`; `SessionKeys` Protocol |
| 4 | Error codes | `protocol/errors.py` `ErrorCode` StrEnum (13 codes); `ErrorPayload.code` stays `str` on the wire |
| 5 | Speech client | Injected `SpeechHttp` owns identity headers; `/segments` parsing in `speech_records.py` |
| 6 | Bridge hygiene | Replay and live speech share `send_segment`; `watch_roots` in `file_watch.py`; `@traced` on the public I/O methods |
| 7 | Worker wire protocol | `speech_worker/protocol.py`: `Op`, `Event`, `ReplyError`, `SEGMENTS_ON`; strict decoding |
| 8 | Engines | `speech/engine/staging.py` for request files; `ResidentEngine(worker, work_dir)` takes its supervisor |
| 9 | Supervisor loop | `_await` split into the loop, `_next_reply` and `_deliver` |
| 10 | Core | `incoming_request(headers, span_name)`; one `_operation` helper behind `traced`; `core/env.py` for shared `.env` checks |
| 11 | Protocol and small fixes | File-tree payloads in `protocol/files.py`; shared `Payload` base in `protocol/base.py`; abandoned segment renders log `speech.segments.abandoned.failed` |
| 12 | Latency tooling (scoped down) | A malformed `bridge.turn.timeline` line is skipped, not fatal; `TurnMode`; `latency/exceptions.py` |

Follow-up: `parse_env_file` moved to `core/env.py`, bringing `bridge/config.py`
under 300 lines.

## Left alone, on purpose

- Closed-set `isinstance` chains in `turn_reply.relay_reply`, `turn_record`
  and `latency/driver`: KISS.
- `TurnAudience`'s one lock: it is the guarantee that a joining page sees each
  frame once.
- Documented top-level `except Exception` guards on background tasks; the
  worker's fault barrier and `print()` (it cannot import `core`).
- `ramp_units` beside `bounded_units`: merging risks moving unit boundaries,
  which changes the voice.
- Raw dicts inside `gateway_*`: that is the parsing edge.
- Synchronous SQLite on the event loop: a real cost, but not a refactor.

## Decision log and gotchas

- **One visible change:** the skills error says "from the agent", not "from
  OpenClaw".
- **Worker line format changed (phase 7):** a segment reply carries its index
  as a top-level integer `segment`, not a float in `diagnostics`. Safe because
  the service and its worker always start together.
- **The two `.env` placeholder sets had drifted.** The shared one in
  `core/env.py` is their union, so each service also refuses the other's
  template value.
- **`TurnController.phase` reads the latest turn's progress**, so a finished
  turn's late "idle" can no longer overwrite a newer turn's phase.
- **`FileTrees.refresh` keeps its per-follower fault barrier.** Narrowing it
  to `BrowserDisconnectedError` would let one broken follower stop every
  page's Files tab; a real failure now logs `bridge.files.follower.failed`.
- **Not done:** typed `_AgentPayload`/`_HistoryPayload` in `gateway_runs` (the
  hand checks are stricter than pydantic's lax mode), and the full `LogLine`
  rewrite of `latency/report.py` (too much churn once the crash was fixed).
- A plain cancellation of an abandoned segment render stays silent: every
  client disconnect produces one.
