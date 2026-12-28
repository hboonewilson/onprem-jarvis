# Plan: log what only the Obsidian plug-in can know

Status: **done** (2026-11-30); moved here 2026-12-01. Every event in the table
below is written, unit tested and documented, and the plug-in shipped with them
as 0.0.21 (`ae3c71c`). Parent: [[plan-client-diagnostics]]
(slice 6 logged the shared taps in `web/core`; this is the host half).
Caused by the capture failure in `docs/tech-debt.md` (2026-11-29).

## Why

Two facts from the day the iPhone captured silence:

- `clients/obsidian/src/view.ts` has 17 event handlers and **none of them
  logged**. Every line that ever arrived from the phone came from deeper in
  `web/core`, as a side effect of something else. Slice 6 of the parent plan
  fixed that for the shared controls, in `web/core` at the controller's public
  methods. It cannot fix it for the host: **`web/core` cannot see Obsidian at
  all, by design.**
- The cause involved the iOS audio session, which Obsidian owns. Nothing in
  the log said what the host was doing — whether the panel was a tab or a
  sidebar leaf, whether the app had been in the background, how the user had
  reached the turn at all.

`web/core/diagnostics.js` ships any `web.host.*` event by prefix, so a host
event needs no list entry: it is visible the moment it is written.

## Goal

Everything about the host that the core cannot see, logged once, with no user
content: counts, sizes, flags and enumerated values only.

## The events

All at `info` unless noted. Field names are checked against `SHIPPED_FIELDS`
in `web/core/diagnostics.js`; a name outside that set is dropped silently, so
every field below is one of its names, used for the nearest honest meaning.
The table in `clients/obsidian/README.md` is the reference for readers of the
log.

| Event | When | Fields |
| --- | --- | --- |
| `web.host.plugin.loaded` | `onload` finished | `ms` |
| `web.host.plugin.unloaded` | `onunload` | `open` (panels open) |
| `web.host.panel.opened` | the view opened | `mode` (`sidebar`/`tab`) |
| `web.host.panel.closed` | the view closed, before the client does | `ms` (how long it was open) |
| `web.host.device.probed` | the panel was built | `mime`, `state`, `outcome` |
| `web.host.command.invoked` | any of the plug-in's commands ran | `action` (the command id) |
| `web.host.ribbon.tapped` | the mic ribbon icon | — |
| `web.host.menu.invoked` | a file or editor menu item | `action`, `mode` |
| `web.host.note.attached` | a note or folder offered to a turn | `action`, `mode`, `outcome` |
| `web.host.quote.added` | a selection kept for the next typed message | `chars` |
| `web.host.quote.cleared` | the quote went with a message, or was removed | `action` |
| `web.host.paste.received` | files pasted into the panel | `files`, `bytes`, `mime` |
| `web.host.drop.received` | files dropped on the panel | `files`, `bytes`, `mime` |
| `web.host.keyboard.shown` | the phone's keyboard took the lower screen | — |
| `web.host.keyboard.hidden` | it gave the screen back | — |
| `web.host.audio.restarted` | `RestartGate` fired after a stalled recording | `code`, `files`, `skills` |
| `web.host.request.failed` (warn) | a bridge GET failed | `outcome`, `code`, `ms`, `error` |
| `web.host.storage.failed` (warn) | the vault's local storage threw | `action`, `error` |
| `web.host.log.dropped` (warn) | host lines were lost waiting for a connection | `chunks` |

## How a host event reaches the bridge

There is one log path and the plug-in does not invent a second: `createClient`
returns the core's `log`, which is `shippingLog(consoleLog(platform.console))`
(`web/core/client.js`). `platform.console` comes from `browserPlatform`, which
`obsidianPlatform` spreads (`src/platform.ts`).

The problem is timing. A host event is at its most valuable before there is a
connection to carry it: the plug-in loads, and the panel opens, long before a
socket is open, and `Transport.send` drops a frame on a closed socket.

So `src/host_log.ts` holds a `HostLog`, made once in `onload` and shared by
the plug-in and every view. It buffers until a view reports an open
connection, flushes in order, and buffers again on a reconnect. The buffer is
capped at 50 lines; over that, the **earliest** are kept — `plugin.loaded` and
`panel.opened` are the ones worth having — and the lost count ships as
`web.host.log.dropped`.

```mermaid
flowchart LR
  main[main.ts onload] -->|event| HL[HostLog]
  view[view.ts handlers] -->|event| HL
  HL -->|buffered until open| sink[client.log]
  sink --> console[console JSON]
  sink --> ship[client.log frame to the bridge]
```

## Decisions

1. **Backgrounding is not logged here.** `web/core/playback_controls.js:33`
   already logs `web.host.visibility.changed` with `visible`, from the view's
   own `visibilitychange` handler. A second event for the same transition is
   the duplication this plan exists to avoid. The gap that remains is that the
   handler reaches the core through `this.client?`, so a visibility change
   with no client is lost; that is the core's call to make, not the host's.
2. **No Obsidian version, no origin, no OS.** Client identity belongs in the
   `hello` frame (parent plan, slice 4): once per connection, not on every
   line.
3. **A wrapper, not an edit to `platform.ts`.** The failed `fetch` and the
   failed storage read are host faults, but `src/platform.ts` is the core's
   seam and was being changed for slice 4 at the same time.
   `src/host_platform.ts` wraps the platform `obsidianPlatform` returns, in
   `view.ts`, so neither file has to know about the other.
4. **The storage wrapper logs and degrades.** A vault whose local storage
   throws must not take the panel with it: a read answers `null` and a write
   is given up, each with a `warn`. The loud part is the log line.
5. **Decisions live in pure modules, wiring in `view.ts` and `main.ts`**, as
   `clients/obsidian/TESTING.md` requires: `HostLog`, `withHostLogging`,
   `KeyboardWatch`, `probeFields`, `attachFields` are all unit tested, and the
   handlers that call them are one line each.
6. **The keyboard's height is not logged.** No name in `SHIPPED_FIELDS` means
   a pixel height, and adding one is a protocol change on both sides
   (`web/core/diagnostics.js` and `onprem_jarvis/bridge/client_log.py`). The
   transition is what moves the layout, so the transition is what ships.

## Not logged, and why

- **The file picker.** `web.ui.file.attached` already carries `bytes` per
  file; the picker adds only which button was pressed, and `Attach a file` is
  the only one there is.
- **The command palette against the phone's toolbar.** Obsidian does not say
  which fired a command, so `web.host.command.invoked` cannot either. Its
  `action` is the command id, which is as far as the host can see.
- **`share.ts`'s own refusals.** The user is told in a `Notice`, and the
  outcome reaches the log as `web.host.note.attached` with
  `outcome: "refused"`. The reason is a sentence about a vault path, so it
  stays out.

## Closing note, 2026-12-01

Moved from `active/` to `completed/`. Checked against the tree, not from
memory:

- all nineteen events in the table are emitted from `clients/obsidian/src/`
  (`main.ts`, `view.ts`, `probe.ts`, `attach.ts`, `host_platform.ts`,
  `host_log.ts`, with `keyboard.ts` deciding the two keyboard transitions);
- `clients/obsidian/test/host_events.test.ts` runs each one through the real
  `toClientLog`, and `host_log.test.ts`, `host_platform.test.ts` and
  `probe.test.ts` cover the pieces decision 5 asked to be pure;
- the reader's table is in `clients/obsidian/README.md`, as the plan required;
- the work shipped in `7bb3c1b` and released as 0.0.21 in `ae3c71c`.

The path was also seen working end to end on 2026-12-01: the development
host's durable bridge log holds `bridge.client.host.plugin.loaded`,
`bridge.client.host.device.probed` and `bridge.client.host.panel.opened` from
one panel opening, buffered before the socket and flushed in order, exactly as
`HostLog` was built to do. That host reports `audio/webm;codecs=opus`, so it is
a desktop Obsidian; the same events from an **iPhone** have not been read from
a log, and cannot be from this machine.
