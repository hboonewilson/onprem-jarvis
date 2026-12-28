# Plan: keep playback out of the capture window

**Status: done** (2026-11-30) · opened 2026-11-30. Confirmed and fixed on the
phone the same day; see "Result" below. One claim about the trigger was
withdrawn on 2026-12-01, in the correction at the end.

## The fault

On iOS inside the Obsidian plug-in, a recording returns zero bytes. The track
is `live`, `muted` is false, `app_muted` is false, and the stream's own level
reads `peak: 0, rms: 0`. Nothing throws. Safari on the same phone, minutes
apart, records 72,297 bytes and transcribes correctly. The capture code is
identical: `clients/obsidian/src/platform.ts` overrides only `fetch` and
`storage`.

## Why the earlier theories were dropped

| Theory | Disproved by |
| --- | --- |
| Narrowband Bluetooth | The byte rate fell to 0.36 KB/s, far below any codec |
| The app's own mute | The user toggled it both ways, no change |
| A missing iOS permission | The toggle is on, and Obsidian's own recorder works |
| A missing key in Obsidian's bundle | Would fail loudly; their recorder works |

Obsidian's core Audio recorder writes `.m4a`, so it uses native iOS code, not
the webview. Its success does not clear the webview.

## The suspect

The bridge log for a failing turn, 2026-11-30:

```
02:16:11.325  client.player.unlock.failed   AbortError
02:16:11.681  client.app.turn.started
02:16:11.687  client.mic.track.checked      live, muted false
02:16:12.602  client.player.unlock.failed   AbortError     <- during capture
02:16:15.554  client.app.recording.stop_tapped
02:16:15.573  client.mic.recording.stopped  bytes 0, peak 0, rms 0
```

`Player.unlock` plays a moment of silence to satisfy the iOS autoplay rule.
`controller.js` called it on **every** tap, including the tap that starts
recording — so playback starts immediately before, and during, capture.

iOS gives an app one audio session. Playback sets that session's category.
Safari manages its own session, so Safari is unaffected. Inside a WKWebView the
**host app** owns it, and Obsidian Mobile 1.15.0 (2026-10-22) added native iOS
voice capture in Quick Capture, which uses it. A session set for playback hands
a webview capture track digital silence: live, unmuted, empty. That matches
every field above, and matches the start date.

The two `AbortError` lines are a second, smaller bug: `tapMain` and `tapMic`
both unlock, and the second `play()` aborts the first.

**This is a hypothesis.** It cannot be proved from here, only on the phone.

## The change

Unlock on the tap that **sends**, not the tap that starts recording. The send
tap is still a user gesture, and it still happens before the reply arrives, so
the autoplay unlock is preserved. The capture window stays free of playback.

- `tapMain` stops unlocking. It dispatches, and `tapMic` decides.
- `tapMic` unlocks only on the send tap, synchronously, before `await`.
  WebKit grants playback only in the gesture's own task.
- `sendText` keeps its unlock. A typed turn captures nothing.
- `playback_controls.js` keeps its unlock. It is not in a capture window.

## How we will know

One voice turn in the Obsidian plug-in on the phone, then the bridge log:

- `bytes` above zero → confirmed, and fixed.
- `bytes` still zero → the session is not ours to lose, and the report goes to
  Obsidian. The `AbortError` lines should be gone either way.

## Risk

The silence plays about 3 ms before `mic.stop()` flushes the last chunk. The
recording is ending, so a lost tail is not a lost turn. If a reply is ever
refused after this change, `reply_blocked` and the replay tap already handle it.

## If it does not work: the next experiment

`web/core/level.js` opens a Web Audio `AudioContext` during capture, through
`createAnalyser` in `client.js`, to read `peak` and `rms`. An `AudioContext`
also touches the iOS audio session.

It is **not** the cause: the fault was recorded on 2026-11-29, before
`level.js` existed. But it is a second thing in the capture window, so if the
unlock change alone does not free the stream, the next build drops the analyser
inside the plug-in and trades `peak`/`rms` for a clean test.

---

## Result: confirmed and fixed, 2026-11-30

One voice turn in the plug-in on the phone, 17:04 UTC:

| Field | Before | After |
| --- | --- | --- |
| chunks | 1 | 12 |
| bytes | 0 | 62,337 |
| peak | 0 | 746 |
| rms | 0 | 163 |
| transcript | 10 characters | 34 characters |
| `unlock.failed` | 2 each turn | none |

22.7 KB/s, against Safari's 23.6 KB/s. The turn finished `outcome: ok`.

`client.player.unlock.succeeded` now appears **after**
`client.mic.recording.stopped`, which is the ordering the change was for.

### Decision log

1. **Unlock on the send tap, not the talk tap.** Both are user gestures, so the
   autoplay rule is satisfied either way. Only one of them is inside the capture
   window.
2. **`tapMain` no longer unlocks at all.** It delegates to `tapMic`, which knows
   which tap this is. This also removed the double `play()` and its
   `AbortError`.
3. **`sendText` keeps its unlock.** A typed turn captures nothing.
4. **`playback_controls.js` keeps its unlock.** Not in a capture window.
5. **`level.js` keeps its `AudioContext`.** It is inside the capture window and
   it does no harm. It also produced `peak` and `rms`, which removed two
   theories.
6. **No bug report to Obsidian.** The cause was ours. Obsidian 1.15.0's use of
   the audio session is legitimate; our ordering was not.
7. **The relaxed-constraints fallback and `mic_dead` stay.** They were built for
   this fault and did not fix it, but both are correct for a host that cannot
   record, and `mic_dead` now clears itself after one good recording.

### What this cost, and why

Four wrong theories came first, three of them blaming the host. The worst named
a cause that could not be tested, taken from a forum report about a camera on a
different device. The fault was found by a log line with eight fields, four of
them added during the investigation.

Written up for a reader, with diagrams, in
`docs/design/design-ios-audio-session.md`.

## Correction, 2026-12-01: the trigger was wrong

This plan said the fault began because Obsidian Mobile 1.15.0 (2026-10-22)
added native iOS voice capture and started using the audio session. The
telemetry built after the fix disproved it.

The first turn carrying client identity reported `client_os: ios/18`, and
Obsidian's changelog says that Quick Capture voice feature **requires iOS 26**.
It was never available on this phone.

The mechanism stands: playback during capture empties the track, and moving the
playback fixed it, measured. **Why the same code worked before about 2026-11-25
is unknown**, and there is no measurement from before the fault, because a
rebuild destroyed the log. Decision 6 above is unaffected: the cause was still
ours, so there is still nothing to report to Obsidian.

Corrected in `docs/design/design-ios-audio-session.md` §5.
