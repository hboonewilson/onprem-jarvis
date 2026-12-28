# Plan: an attachment leaves a mark on the transcript

Status: **done** (2026-11-15).

## The defect

A turn's attachments are invisible once it is sent. The tray chip goes with
the message (by design: a chip left behind would be sent twice), and the
user's transcript entry records `skills` and `files` but never `attachments`
— `withContext(skills, files)` in `web/core/context.js` takes two arguments.

So after sending, nothing on the screen says what went with the turn. Found
on the phone, 2026-11-15: a GPX file was attached, stored and sent (the
bridge logged `attachments: 1`), and the transcript showed only the words.

A referenced file and a skill both leave a chip. An attachment must too.

## What a chip says

The same as a reference: the file's name, as `fileName`/`pathLabel` cut it.
An attachment keeps its own `entry-upload` class, as the tray chips do, so
the two can be told apart by eye — a reference is live and writable, a copy
is neither — but it is the same chip in the same row.

## Why names, not ids

`TurnContextPayload.attachments` holds bridge-issued **ids**, because a
client must never name a path on that route. An id on a chip is unreadable.
The protocol already anticipated this: `TurnRecordPayload.attachments` is a
list of `AttachmentInfo{id, name, bytes}` so a page that reconnects mid-turn
can draw names. The live client has the names in its own tray.

So `turnAttachments` becomes `[{id, name}]` rather than a list of ids:
one source of truth, with `turnContext()` mapping to ids on the way out.

## Slices

1. **The core.** `withContext(skills, files, attachments)`; `turnAttachments`
   holds `{id, name}`; `onTurnStarted` takes the names from the tray before
   clearing it; the `transcript` (voice) path uses them; `adoptTurn` takes
   them from `record.attachments`.
2. **The web page.** `views.js` carries `attachments` into the view model and
   `renderContextChips` draws them; `context.css` styles `.entry-upload`.
3. **The plug-in.** `panel.ts` `entriesOf` adds `attachments`; `view.ts`
   renders them; snapshots updated.
4. **Past sessions.** History stores only `TurnContextPayload`, so a past
   turn has ids and no names, and the store is wiped at session end. Persist
   the names with the turn so a reopened session shows the same chips.

## Decision log

- **`turnAttachments` holds `{id, name}`, not ids.** One source of truth:
  `turnContext()` maps to ids on the way out, and the transcript takes the
  names. A parallel `turnAttachmentNames` array would have rotted.
- **The names come from the tray, before it is cleared.** `onTurnStarted`
  clears the tray in the same reducer, so the lookup happens first. A page
  that joins mid-turn has no tray and takes them from
  `TurnRecordPayload.attachments`, which the protocol already carried for
  exactly this reason.
- **History gained a column, not a new table.** `turns.attachments` holds
  the `AttachmentInfo` list as JSON, added to the schema and bolted onto an
  existing database by `_migrate()`. A turn written by an older bridge reads
  back with an empty list, which is tested.
- **A sent upload keeps its own look.** `.entry-upload` / `.jarvis-entry-upload`
  is dashed, as the tray chip was while it travelled, because a copy and a
  live reference are not the same thing. It carries no `title`: there is no
  path to show, and the bridge deletes the copy when the session ends.
- **The stub bridge learned to keep the names too.** It is the only bridge
  the browser and e2e suites see; leaving it behind would have let them pass
  on behaviour the real bridge does not have.
