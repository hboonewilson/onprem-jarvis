# Plan: diagnostics you can read on the phone

Status: **slices 0-2, 4, 5 and 6 done** (2026-11-30). Slice 3 is the only one
open, and it is parked by the user: the phone panel is wanted, but later. So
this plan stays active. Reviewed against the tree 2026-12-01: unchanged. Both
plans it spawned are finished and now sit in `completed/` --
[[plan-durable-bridge-log]] and [[plan-obsidian-host-diagnostics]].
Parent: [[plan-obsidian-plugin]]. Caused by the capture failure in
`docs/tech-debt.md` (2026-11-29).

## Why

On 2026-11-29 the phone captured silence for an hour. Every voice turn came
back as "Thank you". Finding out why took a whole session, and it ended
without a cause, because:

- The plug-in has **no waveform**: `createAnalyser` does not appear in
  `clients/obsidian/main.js`. The web page has `web/meter.js`; the plug-in
  bundles only `web/core` and `web/past_view.js`.
- The plug-in has **no console** and no on-device log. A phone shows nothing.
- The bridge gets only `MILESTONES` from `web/core/diagnostics.js`.
  `web.mic.muted` is not in that set, so the app's own mute state never
  reached the log. A whole hypothesis could not be tested from the log.
- `web.mic.recording.stopped` logs `track.muted`, the browser's property. A
  track with `enabled = false` reports `muted:false` and `readyState:"live"`
  while it delivers digital silence, so the field cannot tell the two apart.

So the fault had to be inferred from bytes-per-second on the server. That
worked, but it could not name a cause. **The input level is the one
measurement that would have split the problem in two**: a dead stream from
iOS, or a recorder that drops good audio.

## Goal

A phone can answer "what did the mic hear?" without a bridge log, a console,
or a cable. The same numbers reach the bridge log for both clients.

## Slices

| # | Slice | State |
| --- | --- | --- |
| 0 | Byte-rate stall guard: abandon a clip under `SILENT_BYTES_PER_S` | Done 2026-11-29 |
| 1 | `web/core/level.js`: the stream's peak and RMS, injected, testable | Done 2026-11-29 |
| 2 | `Mic` logs `peak`, `rms` and the app's own mute on every recording | Done 2026-11-29 |
| 3 | `web/core/journal.js`: a ring buffer of recent events, and the plug-in panel shows it with the live peak, a copy button and a clear button | Parked: wanted, not now |
| 4 | Client identity in `hello`, protocol v11 → v12 | Done 2026-11-30 |
| 5 | A collector to receive the spans the server already builds | Done 2026-11-29 |
| 6 | Every user action logged at the core boundary, shipped by prefix | Done 2026-11-30 |

## Slice 1: measure the level

`web/meter.js` already reads the mic through an `AnalyserNode`, but it lives
outside `web/core`, it draws bars, and the plug-in does not bundle it. The
measurement belongs in the core; the bars stay where they are.

`Level` takes a `createAnalyser` dependency and reports `peak` and `rms` over
a recording. Where Web Audio is missing it reports `null`, never a guess, the
same way `reportedMime` refuses to guess a MIME type.

## Slice 2: log what the mic heard

On `web.mic.recording.stopped`, add:

- `peak`, `rms`: the stream's own level, independent of the encoder.
- `app_muted`: our `Mic.muted` flag, beside the existing `muted` for the
  track's property. The two differ, and that difference was a blind spot.

Ship `web.mic.muted` too, so a mute toggle is visible in the bridge log.

Both `web/core/diagnostics.js` (`SHIPPED_FIELDS`, `MILESTONES`) and
`onprem_jarvis/bridge/client_log.py` (`ALLOWED_FIELDS`) need the new names.
They are deliberately duplicated and must stay in step; a test asserts it.

**Reading it.** `peak` near 0 with healthy bytes means the encoder lies.
`peak` near 0 with near-zero bytes means iOS gave us a dead stream. A healthy
`peak` with near-zero bytes means the recorder dropped the audio.

## Slice 3: show it on the phone

`Journal` keeps the last N events in memory. It wraps the log function, the
way `shippingLog` does, so nothing else changes. No persistence: this is for
reading now, and a log that outlives the fault invites stale reads.

`clients/obsidian/src/panel.ts` is a pure `panel(state, now)` view model with
snapshot tests, so the view goes there. `probe.ts` is the precedent: it
already puts capability answers in the panel "so a phone's answer can be read
off a screenshot".

Copy-to-clipboard matters more than it looks: it is how a phone's log gets
into a bug report or into an agent's context.

## Slice 4: say which client is talking

Status: **done 2026-11-30**, as protocol v12.

`bridge.session.hello` recorded only `ready`. During the 2026-11-29 session the
log could not say whether the page or the plug-in was at fault, so turns had to
be identified by wall-clock time and the user asked what they had been holding.
The query wanted on day one — every `mic.recording.stopped` with `bytes` 0,
grouped by client — was impossible.

**The identity travels once per connection, in `hello`**, and not as a field on
each event. A per-event field would spend one of `client.log`'s slots, and
`web.mic.recording.stopped` already filled all eight: the most valuable event
was exactly the one that could not have carried it. Sent once, the bridge
stamps **every** `bridge.client.*` line of that connection, including every
event that already existed, and the one place carries four values rather than
one: `client`, `client_version`, `host` and `os`.

Each is a short scalar with a narrow pattern, so a user agent string, a device
name or a serial cannot pass (`HelloPayload`). A platform and a major version
is the whole budget: it separates "iOS 26 broke capture" from "this phone did",
which is all the log needs.

On the bridge the stamp is `client`, `client_version`, `client_host` and
`client_os`, **names disjoint from `ALLOWED_FIELDS`**, so an event's own field
of that name is dropped by the allowlist before the stamp is applied; the
stamp also goes on last. A test asserts the two sets stay disjoint, so adding
`client` or `os` to the allowlist fails loudly rather than shadowing a stamp.

**The field cap went from 8 to 12 with it**, in `ClientLogPayload.fields` and
in `MAX_FIELDS` (`web/core/diagnostics.js`), which mirrors it; a test asserts
the two numbers are equal. The cap, not the usefulness of a field, had become
the limit on all further instrumentation. It is also what makes this a bump
rather than two optional additions: the browser truncates to the cap it knows,
so a client built against 12 against a bridge allowing 8 would lose exactly
its fullest frames.

Where each client's facts come from:

- The page: `browserPlatform` reports `{client: "web", os}` from
  `web/core/identity.js`, which reads a coarse platform out of the agent
  string. No `client_version` — the bridge serves the page, so the page's
  version is the bridge's — and no `host`.
- The plug-in: `clients/obsidian/src/platform.ts`, the file where the host
  already injects its own `fetch` and `storage`. `manifest.json`'s version
  (bundled at build time), `obsidian/${apiVersion}`, and the core's reading of
  the platform with Obsidian's own `Platform` flags as the versionless
  fallback.

**`platform.ts` has no unit test**, as before: the plug-in's `obsidian` import
is types-only, so nothing under `src/` that imports it can be bundled for
`node --test`. The pure part — reading a platform out of an agent string —
lives in the core and is tested there; what is left in `platform.ts` is
mapping, held by `tsc --noEmit` and by the phone check
(`clients/obsidian/TESTING.md`). `Platform.identity` is declared by a module
augmentation in `platform.ts` rather than in `core.d.ts`, which keeps host
facts in the host's file (`docs/tech-debt.md`).

## Decisions

1. **The measurement goes in `web/core`, not in `web/meter.js`.** The meter
   draws; the core measures. Only the core reaches both clients.
2. **No persistence for the journal.** See slice 3.
3. **`peak` is `null`, not `0`, without Web Audio.** A zero would read as
   "the mic heard nothing", which is the very fault being hunted.
4. **v12, not a silent optional field.** See slice 4. The cap is what forces
   it: identity alone would be additive and optional, but a browser that
   truncates to a cap the bridge does not allow loses its best frames.
5. **Ship by prefix, not by a list.** `web.ui.*` and `web.host.*` need no
   entry in `MILESTONES`. The list is kept only for events that are not user
   actions, because twice now a useful event stayed invisible for want of a
   line in it.

## Slice 5: somewhere for the spans to go

Found while answering "custom pipeline or SDK": the server side has been fully
instrumented since v0.1 and **every span was being discarded**, because
`core/observability.py:145` drops them unless `OTEL_EXPORTER_OTLP_ENDPOINT` is
set and no env file set it. `docker compose --profile tracing up -d` now runs
an OpenTelemetry Collector and a Jaeger UI on loopback
(`deploy/tracing/RUNBOOK.md`).

A collector rather than Jaeger alone, which also speaks OTLP, for three
reasons: Jaeger serves no CORS headers, so a browser could never post to it;
two senders on two hosts want one address; and the backend can then change
without touching a sender.

**It would not have caught the 2026-11-29 fault**, and the runbook says so
plainly. The browser creates no spans, so the trace would have shown the same
thing the log already showed. Traces answer "where did the time go"; the
client log answers "what did the client see". Recording that distinction is
half the value of this slice.

## Slice 6: log what the user did, not only what the code did

Status: **done 2026-11-30**.

The capture fault of 2026-11-29 was hard to read for a second reason, found
afterwards: the log recorded what the code mentioned as a side effect and
nothing the user did. `clients/obsidian/src/view.ts` has 17 event handlers and
none of them logged. The "talk" tap had no event at all;
`web.app.recording.stop_tapped` exists only because latency work needed it.

**Shared user actions are logged once, in `web/core`, at the controller's
public method boundary.** The thirteen methods a shell's controls call each log
one `web.ui.*` event at `info`, listed in `web/core/README.md` ("User actions
are logged here, once"). Not in each shell: those taps exist in the plug-in and
in the web page, so logging them per shell would mean two code paths, two names
and two field sets, and then the two clients could not be compared with the
same instrument. A new control must call the controller, so it cannot forget.

The events record **intent, not outcome**: a refused tap still logs, and
`web.ui.main.tapped` carries the resolved action and `disabled`. Fields are
scalars with no user content — `chars` not the text, `bytes` not the file name,
counts not the skill or note names, no session key.

**Shipping is by prefix now.** `toClientLog` ships any `web.ui.*` or
`web.host.*` event with no list entry. `MILESTONES` stays for everything else:
the turn's own `web.app.*` events, the mic's and the player's. A hand-kept list
of names is the recurring failure here — it hid `web.mic.muted` for a whole
session and `web.mic.recording.started` for the capture fault itself; both are
in `MILESTONES` now, along with `web.app.turn.interrupted`.

`web.host.*` ships by prefix before anything emits it, so the plug-in's own
host facts (version, panel mode, backgrounding) are shippable the moment they
are written.

**The rate limit went from 30 to 120 events per 60 s.** One voice turn already
ships 8-10; with taps a busy minute would have been silently truncated. The
limit is there to stop a looping page filling the disk, not to choose which of
a working session's events are kept. The `bridge.client.log.throttled` warning
stays, and is the only sign we are over.

## Not in scope

- A log view in the web page. It has a console and a waveform already.
- Browser-originated spans. The page may not use the OpenTelemetry browser
  SDK (`ARCHITECTURE.md` §5: no npm, no bundler), so this means hand-rolled
  W3C trace context, about 20 lines. Worth doing; it would have gone with
  slice 4, which touched `hello`, and did not, so it is still open.
- Root-causing the 2026-11-29 capture failure. This plan builds the
  instrument; `docs/tech-debt.md` keeps the open fault.
