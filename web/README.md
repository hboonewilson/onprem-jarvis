# web — browser client

Plain ES modules, no framework, no bundler, no npm. Served by the bridge as
static files. Rules: `ARCHITECTURE.md` §5.

Two layers. **`core/` is the client core**: the protocol, turn state, mic,
playback, history and the context tray, with no DOM access, behind one public
API (`core/index.js`). Every client shares it; its own README documents it.
**The files here are the page's shell**: they draw the core's state into the
"Voice Agent" design and wire the page's controls to the core's controller.

| File | Concern |
| --- | --- |
| `core/` | The client core (`core/README.md`), and `core/example/`, the smallest shell |
| `boot.js` | The page's module entry. Exists because the Content-Security-Policy forbids inline script: it applies the waveform bars' `data-h`/`data-d` via CSSOM, then calls `start(window)` |
| `main.js` | `start(window)`: builds the client with `createClient`, wires the DOM and the page lifecycle; verified manually |
| `views.js` | Pure `viewModel(state)`: each `voicePhase` mapped onto the design's Ready / Listening / Thinking / Speaking, with the words for each and the main button's label; thin DOM `render` |
| `page.js` | Page lifecycle: counts and logs backgrounding, reloads on return between turns (iOS stalls the mic after backgrounding), reloads once for a newer bridge |
| `meter.js` | The waveform's real levels: an analyser on the mic while listening; each reply segment decoded separately into a loudness curve read at the playback position (playback itself never goes through Web Audio); decorative motion wherever unsupported |
| `past_view.js` | Pure `pastViewModel(state)` for the transcript panel's title, Past sessions button and list; thin DOM `renderPast` |
| `context_view.js` | Pure `contextViewModel(state)` for the sidebar and tray, with the filter and `context` (which of Skills and Files the backend declares); thin DOM `renderContext` from `<template>`s |
| `files_view.js` | Pure `filesViewModel(state)`: tabs, root picker, rows, notes; thin DOM `renderFiles` |
| `composer_box.js` | The text box's DOM: measures it, applies the core's `autoGrow` height through the CSSOM, and submits the form when the core's `sendKey` says to |
| `main.js`'s `wireAttaching` | The three ways to attach a file: the paperclip's hidden `<input type="file">`, a drop on the composer, and a paste into the box. Each turns a host event into the core's `{name, size, directory, slice}` |
| `sheet.js` | The phone's context sheet: when a swipe down closes it (pure, tested) and the touch wiring |
| `index.html`, `styles.css`, `past.css` | The "Voice Agent" design (`docs/plans/completed/plan-ui-overhaul.md`); dark, Geist |
| `context.css` | The context sidebar (Skills and Files tabs) and the context tray; on phones a bottom sheet with its own copy of the tray. Its last rules hide what `data-context` says the backend cannot do |
| `fonts/` | Geist and Geist Mono variable `woff2`, self-hosted (SIL OFL, `OFL.txt`) |

## Run the tests

```bash
node --test 'tests/unit/web/**/*.test.mjs'    # unit suite (core and page): no network, no hardware
node tests/unit/web/stub/smoke.mjs             # headless round trip over loopback
node tests/unit/web/stub/minimal_shell.mjs     # the minimal shell, on the core's public API only
node --test 'tests/browser/**/*.test.mjs'      # the page in a real Chromium; skips without Playwright
```

Node 22+ (it uses `node:test` and the global `WebSocket`). No `package.json` is
needed: Node detects ES module syntax in `web/*.js` on its own.

The browser suite is the only part with an npm dependency, and it lives
entirely in `tests/browser/` (`tests/browser/README.md`): it catches what the
unit suite cannot see, chiefly a Content-Security-Policy refusal, which is
silent except in the browser console. It skips with its reason when Playwright
is not installed.

## Run against the stub bridge (laptop)

```bash
node tests/unit/web/stub/server.mjs            # http://localhost:8765
node tests/unit/web/stub/server.mjs --port 9000 --tts some.ogg --step-ms 800
```

`localhost` is a secure context, so the microphone works without HTTPS. The
stub never touches the real bridge or the speech models. It replays:

- `hello.ack {ready: true}`
- text turn: `status` → word-by-word `reply.delta` → `reply.final` →
  one reply segment as `tts.chunk` sent in order **2, 0, 0, 3, 1** (out of
  order, a duplicate, and the segment's last chunk before the end), cut from
  `stub/fixtures/tone.ogg`, then the end frame → `status idle`
- voice turn: on the final audio chunk, a transcript naming the byte count and
  the MIME type the browser reported, then the same reply
- type `/drop` to kill the socket mid-turn, `/error` to fail the turn

`tone.ogg` is a 1.5 s 440 Hz sine, mono 48 kHz Ogg/Opus at 32 kbps (the spec's
TTS format), generated with
`ffmpeg -f lavfi -i "sine=frequency=440:duration=1.5" -af volume=0.3 -ac 1 -ar 48000 -c:a libopus -b:a 32k tone.ogg`.

## Manual exit test (needs a real browser, mic and speaker)

Not automated, because it needs hardware. Record the results here when run.

| Check | How | Result |
| --- | --- | --- |
| Text round trip | Type a message; reply streams in, tone plays | not yet run |
| Voice round trip | Tap to talk, speak, tap to send; transcript shows bytes + MIME | not yet run |
| Reported MIME (desktop Chrome / Firefox) | Read the transcript line | not yet run |
| Reported MIME (iPhone Safari, Chrome on iOS) | Same, over the tailnet in slice 5b; expect `audio/mp4` | not yet run |
| Reordered chunks play in order | The tone plays cleanly (a misordered Ogg would not decode) | not yet run |
| Mute keeps the socket open | Mute, run a turn: text arrives, no sound, status never says reconnecting | 2026-10-15, iPhone: pass |
| Mid-turn disconnect recovers | Send `/drop`: error shows, status reconnects to Ready, next turn works, no reload | not yet run |
| Ogg playback on iOS | Phone step; the spec flags Safari Ogg support as patchy | 2026-10-15, iOS 26.6.2: plays when started from a tap (`docs/plans/completed/plan-iphone-test-1-fixes.md` step 0) |
| Reply audio plays without a tap on iOS | Three voice turns in a row on the phone; no Play reply needed | 2026-10-15, iPhone: pass |

The headless `smoke.mjs` already covers all of this except real capture and
real audio output.

## Protocol

The page speaks `docs/design/design-client-protocol.md` through the core. Logs
are JSON lines on the browser console, as `web.<module>.<noun>.<verb>`, with ids
and sizes only — never transcript text or audio.
