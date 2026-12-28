# Design: the client protocol (bridge ⇄ client), v12

This is the public contract every client
speaks, whether it is the web page, an editor plug-in or a script. The source
of truth is `src/onprem_jarvis/protocol/` (the bridge's side) and `web/core/wire.js`
(the client core's side); a change to either changes this document and
`PROTOCOL_VERSION` on both sides together. A client built on the client core
(`web/core/README.md`) gets all of this for free.

## Endpoints

One bridge serves everything from one origin.

| Path | What | Who may use it |
| --- | --- | --- |
| `/ws` | The WebSocket: control frames (JSON text), and audio and attachment frames (binary) | A client whose `Origin` is the bridge's own host or in `BRIDGE_ALLOWED_ORIGINS`, and an allowed tailnet user (`Tailscale-User-Login`, set by `tailscale serve`) |
| `/api/sessions` | `GET`: every kept session, newest first, and which is current: `{current, sessions: [{key, started_at, last_at, turns, title}]}` | An allowed tailnet user. No CORS headers, so a browser page on another origin cannot read it |
| `/api/sessions/{key}/turns` | `GET`: one session's turns in order: `{key, turns: [{turn, at, heard, context: {skills, files, attachments}, reply, outcome, attachments}]}`. The turn's `attachments` (`[{id, name, bytes}]`) name what `context.attachments` holds ids for, because the files themselves are deleted when the session ends | As above |
| `/healthz` | Liveness, `ok` | Anyone who can reach the port |
| anything else | The static web page (`web/`) | As above |

A client served from somewhere else must be listed in
`BRIDGE_ALLOWED_ORIGINS` — the Obsidian plug-in's origin is
`app://obsidian.md` on desktop, `capacitor://localhost` on iOS and
`http://localhost` on Android (`bridge/origins.py`), and each one a
deployment uses is named exactly. and reads the history API through a
non-browser HTTP function (`clients/obsidian/src/platform.ts`).

## Control frames

Every control frame is one JSON object in a text frame:

```json
{"v": 12, "type": "turn.begin", "turn": "…uuid…", "seq": null, "payload": {…}}
```

- `v` is the protocol version, on every frame. A frame with another version is
  refused, and the bridge answers with an `error` naming both versions. A web
  page that finds the bridge newer reloads itself once (`page.js`).
- `turn` names the turn a frame belongs to; absent for frames about the
  connection or the session. `seq` is unused by control frames today.
- Unknown fields are rejected, not ignored, on both sides.

### Client → bridge

| Type | Payload | Meaning |
| --- | --- | --- |
| `hello` | `{v, client?, client_version?, host?, os?}` | First frame on every (re)connect. The optional four say **which client this is**: `client` (`web`, `obsidian`), that client's own version, the host app and its version (`obsidian/1.15.1`; absent for the web page), and a coarse platform (`ios/26`). See **Who is talking** |
| `turn.begin` | `{mode: "text"\|"voice", text?, context: {skills: [name], files: [path], attachments: [id]}}` | Start a turn. The **client picks the turn id** (a UUID) and sends it in `turn`. `text` only for text mode. At most 8 skills (`^[-A-Za-z0-9_]+$`), 20 absolute file paths, and 10 attachment ids. A path in `files` is a file the agent already has and reads live; an id in `attachments` is a copy the bridge holds (see **Attachments**) |
| `turn.abort` | `{}` | Abandon the envelope's turn |
| `reply.replay` | `{}` | Send the envelope's turn's spoken reply again |
| `session.new` | `{}` | Stop any turn, start a fresh agent conversation |
| `skills.list` | `{}` | Ask for the attachable skills |
| `files.sync` | `{root?, epoch?, version?}` | Ask for a Files root's tree, saying which version the client already holds |
| `attachment.offer` | `{ref, name, mime?, bytes}` | Offer a file, before sending any of it. `ref` is the client's own token, echoed back. The bridge answers on `bytes` alone, so a file over a limit costs one frame |
| `client.log` | `{event, level: "info"\|"warn"\|"error", fields}` | A diagnostic for the bridge log. Event `^[a-z][a-z_]*(\.[a-z][a-z_]*){1,3}$`; at most 12 short scalar fields, each a short scalar (`^[a-z][a-z_]{0,31}$` keys); never text the user said or heard. The bridge then keeps only the field names on its own allowlist (`ALLOWED_FIELDS` in `onprem_jarvis.bridge.client_log`) and counts the rest as `dropped_fields` — a field off the allowlist is dropped from the log, not a refused frame. Which client sent it is **not** a field: it is in `hello`, and the bridge stamps it on |

### Bridge → client

| Type | Payload | Meaning |
| --- | --- | --- |
| `hello.ack` | `{ready, turn?, vault_root?, capabilities?, max_attachment_bytes?}` | Handshake answer. `ready: false` means the agent is unreachable; the bridge re-checks every 5 s and sends `ready: true` when it is back. `turn` is the latest turn's record (`{turn, phase, label, heard?, context, reply?, answered, spoken, attachments, error?}`), so a client that reconnects mid-turn picks it up. The record's `attachments` (`[{id, name, bytes}]`) say what the turn's uploads are called, because a client that was not there never saw their `attachment.stored`. `vault_root` is the Obsidian vault's folder on the agent's machine (`BRIDGE_VAULT_ROOT`), for the plug-in to turn a vault-relative note path into a `context.files` path; the "ready again" ack omits it. `capabilities` is `{skills, files, attachments}`. `max_attachment_bytes` is the per-file limit, so a client can refuse a file by name before sending any of it |
| `status` | `{phase, label}` | Progress: `receiving_audio`, `transcribing`, `agent_running`, `synthesizing`, then `idle`, which ends the turn |
| `transcript` | `{text}` | What the user was heard to say (voice turns) |
| `reply.delta` | `{text}` | The next piece of the reply as it streams |
| `reply.final` | `{text}` | The whole reply. The turn is now **answered**: a new `turn.begin` may supersede it |
| `reply.segment` | `{segment, text}` | What the next spoken segment says, just before its audio |
| `error` | `{code, message, retryable}` | Something failed. With a `turn`, that turn is over; without, any turn in flight is |
| `skills` | `{skills: [{name, description}]}` | Answer to `skills.list` |
| `files.snapshot` | `{root, roots, epoch, version, hash, entries: {path: "dir"\|"file"}}` | A Files root's whole tree |
| `files.delta` | `{root, epoch, base, version, hash, patch}` | How the tree changed from `base` to `version`, as JSON Patch. A gap or a hash mismatch means: ask again with `files.sync` |
| `attachment.accepted` | `{ref, id, chunk_bytes}` | That file may be sent. `id` is **the bridge's**, and every binary frame for the upload carries it; `chunk_bytes` is the largest payload one frame may hold |
| `attachment.stored` | `{id, name, bytes}` | The upload is on disk and a turn may carry it. `name` is what it is called **now**, which differs from the offered name whenever the store had to sanitise one |
| `attachment.refused` | `{ref, message}` | That one file will not be taken, with words for the user: too large, or no room. It carries the client's own `ref`, not the bridge's id, so a client can mark the right chip whether the refusal came before or during sending. Not an `error`, which is about the connection or the turn |
| `heartbeat` | `{}` | Every 10 s. A client that hears nothing for about 25 s reconnects |

A frame for a turn the client has already left is ignored.

## Who is talking

One person runs two clients against one bridge: the page in Safari and the
Obsidian plug-in. Before v12 the bridge log could not tell them apart, and the
2026-11-29 capture fault — which hit one client and not the other — had to be
matched to turns by wall-clock time, by asking the user what they had been
holding.

The identity travels **once per connection, in `hello`**, and never as a field
on an event:

- A field on each event would spend one of `client.log`'s twelve slots, and
  `web.mic.recording.stopped` — the most diagnostic event there is — already
  fills eight on its own.
- Sent once, the bridge stamps it onto **every** `bridge.client.*` line of
  that connection, including every event that already existed, at no
  per-event cost, and can carry more than one field could: the client, its
  version, its host app and the platform.

The four values are short scalars, pattern-checked by `HelloPayload`
(`^[a-z][a-z0-9_]*$` for `client`, `^[a-z0-9][a-z0-9._/-]*$` and 32
characters for the rest). That narrowness is deliberate: **nothing here may
identify the person.** A user agent string, a device name or a serial cannot
pass the pattern, so the one field where PII would be tempting cannot carry
any. A platform and a major version is the whole budget.

All four are optional, so a client that sends only `v` still connects. They
are not a way around the version guard, though: the bridge refuses a `hello`
whose `v` is not its own, so an **older client cannot connect at all** and
never reaches the point of describing itself. The optionality is for a client
of the right version that has nothing to say — `onprem_jarvis.latency` drives
the bridge like a browser and names no client.

On the bridge the identity is logged once at `bridge.session.hello` and goes
on every `bridge.client.*` line as `client`, `client_version`, `client_host`
and `client_os`. Those names are **disjoint from the event allowlist**
(`onprem_jarvis.bridge.client_log`), so an event's own field cannot shadow
them; the stamp is also applied last. The query that was impossible on day
one — every `mic.recording.stopped` with `bytes` 0, grouped by client — is one
`jq` filter now.

What each client reports:

| | `client` | `client_version` | `host` | `os` |
| --- | --- | --- | --- | --- |
| The web page | `web` | absent: the bridge serves the page, so its version is the bridge's | absent: the page is its own host | `ios/26`, `macos`, … read from the agent string |
| The plug-in | `obsidian` | the plug-in's `manifest.json` version | `obsidian/<apiVersion>` | as above, falling back to Obsidian's own platform flags without a version |

## Binary frames

Audio and a file's bytes never travel as JSON. Each binary frame is:

```text
| uint32 big-endian header length | UTF-8 JSON header (≤ 4096 bytes) | raw bytes |
```

The header's `kind` says which frame it is. **An audio header says no `kind`**:
audio was the only binary frame before v11, so this is the shape every
deployed peer already sends, and a missing `kind` means audio.

### Audio

The header is `{turn, seq, final, mime?, segment?, segment_final?}`.

- **Client → bridge (`audio.chunk`):** after `turn.begin {mode: "voice"}`, the
  recording streams as chunks (`seq` from 0, about every 250 ms), then one
  empty chunk with `final: true`. Concatenated in `seq` order they make one
  file. `mime` is what the recorder actually produced (`audio/webm;codecs=opus`,
  `audio/mp4` on iOS), and is omitted rather than guessed.
- **Bridge → client (`tts.chunk`):** the reply arrives as **segments**, about a
  sentence each, rendered as they are ready. Each segment is a complete
  Ogg/Opus file split over frames carrying `segment` (from 0), with
  `segment_final: true` on its last frame; `seq` runs from 0 across the whole
  reply. A last frame with `final: true`, no segment and no audio ends the
  reply. Frames may arrive out of order; order them by `seq`.

### Attachments

The header is `{kind: "attachment", id, seq, final}` and nothing else: the
name and the type were declared in `attachment.offer`, so the binary frames
carry no user content at all, and a relay or a log can handle one without
going near what the file is.

Client → bridge only. After `attachment.accepted`, the file streams as chunks
of at most `chunk_bytes` (`seq` from 0), with `final: true` on the last, which
may carry no bytes. The bridge answers `attachment.stored` once it is written.

## Attachments: a file the bridge holds

A turn can carry a file two ways, and they are not interchangeable.

| | A **reference** (`context.files`) | An **attachment** (`context.attachments`) |
| --- | --- | --- |
| What travels | a path | the bytes |
| The agent reads | the live file | the bridge's copy |
| It can write back | yes | only into the copy |
| Needs | the file on the agent's machine, inside `BRIDGE_FILE_ROOTS` | nothing |
| Works from a phone | no | yes |

A client never names a path for an attachment: it sends an id the bridge
issued, and the bridge resolves it. There is therefore no client-supplied path
on this route and nothing to traverse. A bridge with no attachment store
declares `capabilities.attachments: false`, and a client then offers no
paperclip.

## A turn, start to finish

1. Connect to `/ws`, send `hello`, wait for `hello.ack {ready: true}`.
2. Send `turn.begin` with a new turn id (and, for voice, stream `audio.chunk`s).
3. Show `transcript`, `reply.delta`s and `reply.final` as they come. After
   `reply.final` the client may start the next turn.
4. Play `tts.chunk` segments in order as each completes, captioned by
   `reply.segment`.
5. The turn ends on `status {phase: "idle"}` for it, or on an `error`.

A reply missed while the client was away stays on the bridge: `reply.replay`
sends its audio again, and the history API has its text.
