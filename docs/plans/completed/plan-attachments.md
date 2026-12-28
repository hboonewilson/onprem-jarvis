# Plan: attachments

Status: **done, all nine slices** (2026-11-12). Landed after
[[plan-composer-multiline]], whose text box holds the chips and takes the
drop. Parent: [[plan-open-source]].

## Goal

Send files with a turn, from any client, the way Telegram does: a paperclip,
a drag, or a paste. Markdown, PDFs, images, archives — no type allowlist. It
must work from a phone, where nothing the user owns has a path on the agent's
machine.

## The distinction this rests on

A turn can carry a file two ways, and they are not interchangeable.

| | A **reference** | An **attachment** |
| --- | --- | --- |
| What travels | a path string | the bytes |
| The agent reads | the live file | the bridge's copy |
| It can write back | yes | only into the copy |
| Needs | the file on the agent's machine, inside a root | nothing |
| Works from a phone | no | yes |

References are what exists today: the Files tab and vault notes, resolved
through `BRIDGE_FILE_ROOTS` and `BRIDGE_VAULT_ROOT`, carried in
`TurnContextPayload.files` as absolute paths. This plan adds attachments
beside them and **keeps both**, because collapsing to attachments would cost
the agent the ability to edit the note you asked it about.

The clients must show which is which. Same filename on the same-shaped chip
behaving differently is how "I asked it to fix my note and nothing changed"
happens. So a reference chip and an attachment chip are visibly distinct,
each says which it is in its tooltip, and attaching a vault note to a bridge
with no `BRIDGE_VAULT_ROOT` says *copy* on the chip rather than quietly
degrading.

## Why the bytes go over the WebSocket

The bridge is not an ASGI application. It is `websockets`, answering static
files and `/api/` GETs from `process_request` (`bridge/server.py`), a hook
that never reads a request body. `POST /api/attachments` would mean adding
uvicorn and Starlette to the bridge — a dependency, and a second HTTP surface
to secure.

Binary WebSocket frames need neither. `protocol/audio.py` already established
the shape — `uint32` header length, UTF-8 JSON header, raw payload — on a
connection that is already authenticated, already origin-checked, already
behind `tailscale serve`, and already capped at `MAX_BROWSER_FRAME_BYTES`.
The Obsidian plug-in gets it for free, because it shares `web/core`.

`AudioHeader` is `extra="forbid"` and requires `turn`, so an attachment frame
can never be misread as audio: it fails validation loudly. It needs its own
header anyway, because you attach *before* a turn exists, so there is no turn
id to put in one.

## The exchange

```mermaid
sequenceDiagram
    participant C as Client
    participant B as Bridge
    participant A as Agent
    C->>B: attachment.offer {ref, name, mime, bytes}
    alt within limits
        B-->>C: attachment.accepted {ref, id}
        loop chunks
            C->>B: binary frame {id, seq, final} + bytes
        end
        B-->>C: attachment.stored {id, name, bytes}
    else over a limit, or too many
        B-->>C: error {code, message}
    end
    C->>B: turn.begin {context: {attachments: [id]}}
    B->>A: AgentRequest(files = references + stored paths)
```

Two properties are deliberate.

**The size is refused before a byte is buffered.** The offer declares the
length and the bridge answers on it, which is the lesson of
`speech/body_limit.py`: a limit applied after buffering has already spent the
disk it was meant to protect. The per-frame and running totals stay as the
backstop for a client that lies in its offer.

**The client never names a path.** It sends an id the bridge issued, and the
bridge resolves id to path itself. There is no client-supplied path anywhere
in the attachment route, so there is no traversal surface to get wrong — the
Files tab's `FileTrees.resolve` check exists because references do carry
paths, and this route needs no equivalent.

Ids are issued per connection and scoped to the session, so one client cannot
attach another's upload.

## The store

Decided with the user, 2026-11-12.

```text
<BRIDGE_ATTACHMENT_ROOT>/<session>/<id>/<name>    file 600, dirs 700
```

| | |
| --- | --- |
| Per file | 25 MB (`BRIDGE_MAX_ATTACHMENT_BYTES`) |
| Per turn | 10 files, 50 MB |
| Lifetime | deleted on End session, and the whole root swept on startup |

- The root must be readable by the agent, and at the same path the agent
  reads — the same constraint `BRIDGE_FILE_ROOTS` documents. Unset, the
  bridge declares no attachment capability and the clients hide the
  paperclip, exactly as they hide an undeclared Files tab.
- **The on-disk name is sanitised and never trusted.** The `<id>/` directory
  is what makes a name collision or a `../` impossible, so the sanitiser is
  for legibility — the agent sees `report.pdf`, not an opaque id — and not
  the thing standing between a client and the filesystem.
- Nothing is ever executed, read as a format, or sniffed. The bridge writes
  bytes and hands over a path.
- Startup sweeps the root rather than trusting the last run to have cleaned
  up after itself: a bridge that was killed mid-session leaves files behind.

## Logging

Filenames are user content and can carry PII, so they are **not** logged. An
attachment logs `id`, `bytes`, `mime`, `name_chars` and the session — which
is enough to debug a failed upload and nothing about what the file is. This
is the existing rule (AGENTS.md §5, "log IDs and sizes"), and it is worth
stating because a filename is the obvious thing to put in the log line.

## The protocol version moves to v11

New message types (`attachment.offer`, `attachment.accepted`,
`attachment.stored`), a new binary frame kind, and a new field clients
*send* (`context.attachments`). Each one alone would bump it; together there
is no question. Every deployed page and plug-in will refuse to connect until
updated, which is the point: a bridge on v10 ignoring `context.attachments`
would let the user believe they attached a file the agent never saw. A silent
wrong answer is worse than a refused connection.

## Slices

| # | Slice | Where |
| --- | --- | --- |
| 1 | Framing extracted and shared; `AttachmentHeader`, encode/decode, `peek_kind` | `protocol/framing.py` (new), `protocol/attachments.py` (new), `protocol/audio.py` |
| 2 | The three control messages, `context.attachments`, `v11` | `protocol/payloads.py`, `messages.py`, `codec.py` |
| 3 | `AttachmentStore`: write, quota, sanitise, resolve, prune, sweep | `bridge/attachment_store.py` (new), `bridge/config.py` |
| 4 | Session wiring: offer, accept, frames, stored; ids to paths at `turn.begin` | `bridge/session.py`, `bridge/turn_ports.py`, `bridge/app.py` |
| 5 | Client core: the upload state machine, chips with progress, errors | `web/core/attachments.js` (new), `state.js`, `controller.js` |
| 6 | The page: paperclip, `<input type="file" multiple>`, drag-and-drop, paste | `web/index.html`, `web/main.js`, `web/context_view.js`, `web/styles.css` |
| 7 | The plug-in: OS picker, the note's route, paste, drop | `clients/obsidian/src/view.ts`, `attach.ts`, `panel.ts` |
| 7a | The iOS share sheet, through a Shortcut and an `obsidian://` link | `clients/obsidian/src/share.ts`, `main.ts` |
| 8 | Docs: the capability, the env vars, the retention rule, the two chip kinds | `README.md`, `deploy/*-SETUP.md`, `web/README.md`, `clients/obsidian/README.md` |

All nine are done.

Slice 3 before slice 4 and slice 5 before 6 and 7, so the store and the
upload machine are both tested with no socket and no DOM in sight.

## Tests

**Python unit** (`tests/unit/protocol/`, `tests/unit/bridge/`)

- Framing: header round trip; a truncated frame; a header over
  `MAX_HEADER_BYTES`; a corrupt length prefix; an attachment header rejected
  by `AudioHeader` and an audio header rejected by the attachment decoder;
  `peek_kind` on a frame it does not otherwise understand.
- Store: a file lands with mode 600 under `<id>/`; `../../etc/passwd`,
  a NUL, an empty name, a name of 300 characters, two files of the same name
  in one turn, a non-UTF-8 name; the per-file cap; the per-turn count and
  byte caps; a client whose frames exceed its offer; resolve of an unknown
  id, of another session's id, of an id whose upload never finished; prune on
  End session; the startup sweep.
- Session: the offer/accept/stored sequence; an over-limit offer answered
  with an error and no directory created; a connection dropped mid-upload
  leaves nothing resolvable; `turn.begin` with references and attachments
  together produces one ordered `AgentRequest.files`.
- Logging: `caplog` asserts the stored event carries `bytes` and `mime` and
  **no filename** — the rule is only real if a test fails when someone adds
  one.
- Capability: no `BRIDGE_ATTACHMENT_ROOT` means `capabilities.attachments`
  is false and an offer is refused.

**Web unit** (`tests/unit/web/core/attachments.test.mjs`) — queueing; a file
over the limit rejected locally with a message, before any frame; the
eleventh file in a turn; chunking and progress; `attachment.stored` solidifying
a chip; removing a pending upload and removing a stored one; an error mid-upload
leaving the composer usable; the tray cleared by a turn.

**Browser e2e** (`tests/browser/attachments.test.mjs`) — real Chromium via
the existing harness: `setInputFiles` a Markdown file, assert the chip, send,
and assert the frames the bridge received are an offer, bytes, and a
`turn.begin` naming that id; drag-and-drop with a synthetic `DataTransfer`;
paste an image from the clipboard; an oversized file shows an error and sends
nothing. Console clean throughout.

**Obsidian** — `panel.test.ts` snapshots a tray holding one reference and one
attachment, and the no-vault-root case where a note becomes a copy;
`attach.test.ts` covers which route a vault note takes. The real-Obsidian and
phone steps go in `clients/obsidian/TESTING.md` for a human.

No `behave`. The repo has pytest, `node:test` and Playwright, which cover
these three layers; adding a fourth runner is a dependency to ask about, not
a thing to slip into a feature.

## Out of scope, deliberately

- **Images as images.** The agent gets a path, not a vision payload. Whether
  OpenClaw looks inside a PNG is its business, and a client-side preview
  thumbnail is a later slice.
- **HEIC.** An iPhone will send `image/heic`. It is stored as it arrives; no
  conversion.
- **Resumable uploads.** A dropped connection loses the upload and the chip
  says so. Retry is the user tapping again.
- **The bridge reading attachments back out.** No download endpoint; the
  bytes go one way.

## The iOS share sheet

Asked for mid-build (2026-11-12). **A plug-in cannot be a share target**: the
sheet lists app extensions, which live in the host app's binary, so only
Obsidian itself could offer one. A plug-in can answer a URL, and Shortcuts can
both take a share and open a URL, so one Shortcut bridges them: it saves the
shared file into the vault and opens
`obsidian://onprem-jarvis-attach?vault=…&folder=Attachments`.

`folder=` means *the newest file directly in there*, which is what keeps the
Shortcut to two actions — it never has to get the file's own name into the
URL. `file=` names one exactly. Either is checked before anything is read: the
link comes from outside Obsidian, so a vault path must be relative and must
not climb out of the vault.

Dragging a note out of Obsidian's own explorer is **not** handled: it is an
internal drag carrying a vault path with no `File` behind it, and the note
menu already attaches a note and now routes it correctly.

## Decision log

- 2026-11-12: **The iOS share sheet through a Shortcut** (user, mid-build),
  because no plug-in can register a share extension. `folder=` attaches the
  newest file so the Shortcut needs no text handling.
- 2026-11-12: **References and attachments both, visibly distinct** (user,
  after asking why the question came up): a vault note stays a path when
  `BRIDGE_VAULT_ROOT` is set, so the agent can still edit it; everything else
  uploads, and a vault note uploads too when there is no vault root, which is
  what lets the plug-in work against a bridge on another machine.
- 2026-11-12: **25 MB per file, 10 files and 50 MB per turn, deleted on End
  session and swept at startup** (user).
- 2026-11-12: **Bytes travel as binary WebSocket frames**, not `POST`,
  because the bridge's `websockets`-based `process_request` cannot read a
  request body and HTTP would cost a dependency. **The client sends ids, never
  paths.** **`PROTOCOL_VERSION` moves to v11**, since an older bridge would
  otherwise drop attachments silently.

## What it cost, and what was found

Nine commits. New tests: 24 protocol, 22 attachment messages, 53 store, 13
uploads, 11 bridge wiring, 17 client core, 11 controller, 14 view model, 9
browser, 16 plug-in (including the share link). Every new module at 100%.

Four findings worth keeping.

**The stub bridge was more permissive than the real one.** Truncating an
upload to a single `final` chunk left every browser test green, because the
stub went on accepting chunks after the upload was stored, where
`AttachmentStore` raises. A stub that does not enforce the contract lets an
end-to-end test pass on a sequence the bridge would refuse. Found by fault
injection, which is the only thing that would have found it.

**A refusal needs its own message.** `error` frames are about the connection
or the turn, so a client receiving one cannot tell which upload died and can
only fail them all. `attachment.refused` carries the client's own `ref`,
which works whether the refusal came before an id was issued or part way
through sending — so the bridge keeps a per-connection id-to-ref map.

**An unresolvable attachment must end the turn.** Skills and file paths are
dropped when the bridge cannot vouch for them, because the turn still answers
without them. An attachment is different: the user uploaded a file and asked
about it, so answering anyway is a confident reply about something the agent
never read. Exactly the reasoning that forced the version bump.

**The agent seam never moved.** `Briefing` turns an id into a path, so a file
sent from a phone and a file the agent already had are indistinguishable by
the time a request leaves it. `agent_openclaw`, `agent_openai` and
`agent_echo` are untouched.

## Still needs a human

Nothing automated here can reach these:

- ~~The paperclip and a real photo-library pick on the iPhone~~ — **run,
  2026-11-16.** `npm run phone` step 8: iOS's own picker, the chip went solid,
  the turn carried the file, the agent read it.
- The **Send to Jarvis** Shortcut, end to end from another app's share sheet.
  **Parked 2026-11-16**, by the user's decision: the route stays shipped, the
  requirement to verify it does not
  ([[plan-ios-share-sheet-check]]). It was step 9 of the phone check and has
  been removed from it: its proof was written by any attachment, so step 8's
  photo passed it.
- ~~`npm run e2e` in real Obsidian~~ — **run, 2026-11-12.** It is headless
  (`scripts/e2e.sh` brings its own Xvfb) and runs on this ARM dev host:
  Obsidian 1.15.1, both layouts, 23 tests each, green. Fault-injected: with
  the upload's bytes never sent, all four attachment cases fail.
- A real agent reading an attached file: the browser suite proves the bytes
  reach the bridge, not that OpenClaw opens the path.
