# Plan: fixes from iPhone user test 1

Status: **done** (2026-10-15), checked on the iPhone. Source:
`docs/onprem-jarvis/usertest-iphone-1.md` and the bridge and speech logs of
the test.

## What the test showed

- iPhone recording worked: 5 of 5 transcribed, sent as
  `audio/mp4; codecs=mp4a.40.2`.
- **Reply audio never played**: "The browser blocked reply audio."
- **"I still need to tap Stop"**: 4 of 5 voice turns were cancelled by Stop,
  each after the reply text had arrived, during "Preparing speech…".
- Speech kept rendering for cancelled turns.

One cause behind the two bugs: synthesis took ~10 s, the answer was already
visible, and Stop looked like the next step.

## Step 0: phone audio check

A throwaway page on iOS 26.6.2 (Chrome for iOS, which is WebKit) played the
slice 1 Ogg six ways. **Autoplay only, not the format.**

| Path | Result |
| --- | --- |
| Ogg/Opus, `play()` on tap | heard |
| AAC, `play()` on tap | heard |
| Ogg, new `Audio` 5 s after the tap (the app at the time) | `NotAllowedError` |
| Ogg, one `Audio` unlocked on tap with silence, `src` swapped 5 s later | heard |
| Ogg, `AudioContext` resumed on tap, played 5 s later | heard |
| AAC, unlocked `Audio`, played 5 s later | heard |

`canPlayType("audio/ogg; codecs=opus")` is `"probably"`.

## What shipped

1. **Reply audio plays on iOS:** one `<audio>` element, unlocked inside the
   tap that starts a turn, plays every reply. A blocked reply gets a **Play
   reply** action, and the error names the real cause.
2. **The answer releases the turn:** after `reply.final`, Stop is hidden and
   the mic and text box are enabled; a new turn supersedes the old one.
3. **Mute says what it does** (later replaced by the UI overhaul).
4. **`client.log`** (protocol v2): allowlisted browser events reach the bridge
   log as `bridge.client.<event>` (the `web.` prefix dropped), at most 30 per
   minute per connection. Transport events are never shipped: they would loop
   on a dead socket.
5. **Faster speech and real cancellation:** the resident worker
   (`plan-speech-warm-worker.md`).

## Gotchas

- A tap to send is not a recent enough gesture for a reply that arrives
  seconds later. Unlock inside the tap, before any `await`.
- The forced blocked-reply path was not exercised on the phone; unit tests
  cover it.
