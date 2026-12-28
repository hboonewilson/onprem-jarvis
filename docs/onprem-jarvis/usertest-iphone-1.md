# Jarvis v0.1 User Test 1: iPhone

Date: 2026-10-15, from the commit that recorded it (`e4be7bf`) and from
`plan-iphone-test-1-fixes.md`, which was closed the same day. A record of one
session on one phone.

## Test setup

- Device: iPhone
- Connection: Tailscale
- URL: https://gpu-host.<tailnet>.ts.net/
- Test type: End-to-end Jarvis v0.1 test

## Overall result

Amazing test. I was able to communicate with the agent using text and text-to-speech.

## Feedback and issues

- The user interface needs substantial visual and interaction improvements to its overall look and feel.
- Bug: After tapping to talk and then tapping send, I still need to tap stop.
- No text-to-speech audio was returned for the Jarvis reply.
- Clarify what the mute button does.

## Outcome

The bugs were fixed in `docs/plans/completed/plan-iphone-test-1-fixes.md`
(reply audio, Stop, mute) and the look in
`docs/plans/completed/plan-ui-overhaul.md`.
