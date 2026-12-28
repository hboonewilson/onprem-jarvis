# Plan: UI overhaul to the "Voice Agent" design

Status: **done** (2026-10-16): slices 1-3 and a real End session, merged
(`703256b`). Source: iPhone user test 1 and the "Voice Agent" canvas (claude.ai
artifact `F9JAPrdLqi89js7AiTUgAD`).

## Goal

The design: a dark ground, Geist and Geist Mono, light ink for the user and
amber for the agent (**color says who holds the floor**); a central circle
with a waveform and a state label (Ready, Listening, Thinking, Speaking); one
control row of mic mute, a large main button and End session; agent volume;
the transcript in a side panel on desktop and a sheet on phones.

## What shipped

| Slice | What |
| --- | --- |
| 1 (`734412d`) | The design with every real app state mapped onto its four, tap-to-interrupt, mic mute, volume, End session |
| 2 (`9e4b086`) | Live captions: protocol v4 `reply.segment`, each segment's text just before its audio |
| 3 | A real waveform from mic and playback levels (`web/meter.js`) |
| End session | Protocol v5 `session.new`: the bridge rotates the session key (`bridge/voice_sessions.py`) |

Geist is self-hosted in `web/fonts/` (SIL OFL): no third-party request.
Dropped from the design: the session timer, the Settings button, and partial
"Hearing you…" transcripts (no streaming STT).

## Decision log

- 2026-10-16: **Mute is mic mute plus agent volume** (user); muting the voice
  is volume 0.
- 2026-10-16: **While the mic is muted, Start talking is disabled.** A muted
  recording is silence, and Whisper hears silence as "Thank you". Muting
  mid-recording keeps it going.
- 2026-10-16: **Interrupt** stops playback, aborts the turn and starts
  recording in the same tap. Tap-to-interrupt, not barge-in.
- 2026-10-16: **iOS ignores `HTMLMediaElement.volume`**, so where setting it
  does not stick, the slider is a voice on/off switch.
- 2026-10-16: **The waveform reads playback levels from a separately decoded
  copy** of each segment, not by routing the audio element through Web Audio,
  so the iPhone's proven playback path is untouched. The mic analyser's
  context is suspended when listening ends, so iOS does not keep playback on
  the earpiece.
- 2026-10-16: **End session rotates the session key** (user), instead of
  `sessions.reset`, which needs `operator.admin`. The bridge moves to
  `<OPENCLAW_SESSION_KEY>-<UTC stamp>` and saves it in `BRIDGE_STATE_DIR`;
  old conversations stay on the gateway under their keys. Old keys pile up;
  deleting them needs admin.

## Gotchas

- **`/new` sent through `chat.send` is not a reset.** Probed on a throwaway
  key, the agent still recalled a word after it.
- **End session resets the conversation, not the agent's memory.** On the
  phone the agent still recalled "pineapple" in the new session: it found it
  with `memory_search` in its workspace's long-term memory, written when it
  was asked to "remember". By design.
