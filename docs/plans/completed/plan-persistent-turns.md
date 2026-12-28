# Plan: turns that outlive the page

Status: **done** (2026-10-18). All three slices built, phone-tested and merged
(`7310d0d`, `5bbae70`, `f0141dc`; merged in `d1a6aea`).

## Goal

Leaving the page on a phone closed the socket, and with it the turn: the agent
run was aborted and the reply lost. Now the bridge owns the turn, keeps the
last reply's audio to play on return, and keeps session history behind an API.

## What shipped

- **Slice 1, protocol v9.** One `TurnController` per bridge, sending through a
  `TurnAudience` (`turn_audience.py`) of every attached page. A socket closing
  only leaves the audience. The turn is recorded as it runs
  (`turn_record.py`), and `hello.ack` carries that record so a returning page
  catches up.
- **Slice 2, protocol v10.** `LastReply` (`last_reply.py`) keeps the latest
  turn's spoken sentences in memory, capped at 20 MB. `reply.replay` resends
  them to the asking page; `replay_unavailable` when gone. The page shows a
  reply card.
- **Slice 3.** `TurnHistory` (`history.py`): `history.sqlite3` in
  `BRIDGE_STATE_DIR`, mode 600, text only. `GET /api/sessions` and
  `GET /api/sessions/{key}/turns` (`history_api.py`) behind the `/ws` user
  check. Sessions unused for 5 days are swept at startup and hourly. The
  transcript and Past sessions read from it.

## Decision log

User decisions, 2026-10-17:

- **Leaving the page, the turn carries on.** Only a new turn, Stop or End
  session aborts.
- **Only the last reply's audio is kept**, in memory. No archive.
- **Coming back mid-reply: no live playback of the rest.** The text grows on
  screen; the card appears when the reply is done and plays from the start.
- **The card:** prominent for a reply you missed, a small replay chip
  otherwise.
- **The 5-day sweep deletes Jarvis's copies only**, never the agent's
  conversation.
- **One history per bridge**, as each talks to its own agent.

As built:

- **The record is built from the frames as redacted and sent**, so it cannot
  disagree with what a watching page saw. One lock covers recording and
  sending, and a page joins inside it: each frame is either in its greeting or
  delivered after it, never both, never neither.
- **The player only plays turns this page started**, so an adopted turn is
  never heard: "no live playback on return" falls out of that.
- **A cut-off recording is dropped when its page's connection closes**: only
  that page could send the rest.
- **"Missed" is derived, not stored**: the page remembers the last turn it
  heard (saved, so it survives the reload on return). A reply with audio and
  another turn id is missed: the big card with its first 140 characters.
- **Saved from the record** when a turn ends, when the next replaces it, and
  before End session forgets it. A dropped recording is not saved. Outcome:
  `answered` once the reply text is in, else the error code, else
  `interrupted`.
- **The current session before its first turn ends answers `[]`**, not 404.
- **Past sessions live in the transcript panel**, not the sidebar.
- A history that cannot open is logged and the bridge serves on without it.

## Not done

- Every reply's audio on disk.
- Playing while the phone is locked: iOS keeps background sound only for a
  single streaming `<audio>` element, not the segment player.
- Deleting the agent's conversation: may need `operator.admin`, which the
  bridge deliberately lacks.
- The in-memory record and last reply do not survive a bridge restart.
