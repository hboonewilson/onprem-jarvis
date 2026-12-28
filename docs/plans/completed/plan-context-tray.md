# Plan: context tray — skills and files for the next turn

Status: **done** (2026-10-17). All three slices built, phone-tested and merged
(`a0f77a3`, `de8ca51`).

## Goal

A sidebar with **Skills** and **Files** tabs, and a "Context for your next
turn" tray. Picked skills and files go with the next voice or text turn; the
chips show on that message in the transcript, then the tray empties. On phones
the sidebar is a bottom sheet.

## What shipped

- **Skills** (protocol v6): the bridge lists the agent's usable,
  user-invocable skills from OpenClaw's `skills.status` and sends only
  `{name, description}`. A turn's skills reach the agent as `$name`
  references, at most 8.
- **Files** (v7): a light tree of each `BRIDGE_FILE_ROOTS` folder, mounted
  read-only at the same path, so what the page shows is what the agent opens.
  At most 20 paths per turn, each checked against the current tree; a folder
  travels with a trailing `/`. File contents never pass through the bridge.
- **Heartbeat** (v8): every 10 s; the page reconnects after 25 s of silence.
- **Mobile**: the sidebar as a bottom sheet with a grab handle and swipe to
  close (`web/sheet.js`).

The OpenClaw message (`agent_openclaw.openclaw_message`): brief prompt, `$skill`
references, "Files and folders for this turn:", then the words. Logs carry
counts only, never names or paths.

## Sync

- **Entries:** per root, a flat map `relative path → "dir"|"file"`, no mtime:
  the tree shows names, so a content edit is not a change.
- **Version:** a counter per root plus a random per-start **epoch**, so a
  restarted bridge's version 3 is never taken for the old one's.
- **Hash:** SHA-256 over sorted `path NUL kind LF` lines, computed the same
  way in Python and the browser (`crypto.subtle`, which needs the HTTPS
  `tailscale serve` page).
- **Messages:** `files.sync` (with the held epoch and version), answered by
  `files.snapshot` or, if the version is in the last `DELTA_HISTORY` (64)
  deltas, the missed `files.delta {base, version, hash, patch}`. Each disk
  change pushes a delta to every follower.
- **The browser applies a delta only onto `base`**, then checks the hash; on a
  gap or mismatch it asks for a snapshot. Wrong state never survives.
- **Patch:** RFC 6902 from `jsonpatch.make_patch`. It emits `move` for
  renames, so `move` is part of the protocol.
- **The bridge rescans the whole root** on each batch of watchfiles changes
  (about 1,200 entries, milliseconds), off the event loop. Simpler than
  applying events one by one, and it cannot drift.
- **Ignored:** dotfiles and dot-folders, `node_modules`, `.venv`, caches,
  `dist`, `build`, and anything resolving outside a root.

## Decision log

- 2026-10-16: Roots are `~/repos` and the Obsidian vault (user).
- 2026-10-16: **Skills go as OpenClaw `$name` references**, the mechanism
  behind Telegram's `/skill` (user). OpenClaw resolves them on gateway turns
  too, up to eight per message, and its lookup matches the raw skill name
  case-insensitively, so no sanitizing is needed. Checked live on a throwaway
  key: references resolve behind the brief prompt.
- 2026-10-16: **Tree sync is watchfiles + JSON Patch + a version/hash
  handshake.** Rejected: iroh (browser only via Wasm, relay-only, Python
  bindings paused) and Yjs/pycrdt (a multi-writer CRDT for a one-writer
  mirror; the upgrade path if the phone ever edits the tree).
- 2026-10-16: **File-tree messages skip redaction** (`send_unredacted`): names
  come from the approved roots, and a redacted name would fail the hash check.
- 2026-10-16: The tray shows a voice turn's context, locked, as "Context for
  this turn" until the turn ends; it empties on send otherwise.
- 2026-10-16: Folders can be picked (user): a "+" on the row adds it.
- 2026-10-16: A first unit over 100 characters is cut at a clause, and later
  units are ramped to the queued audio (`ramp_units`). Since replaced by
  `bounded_units` (`plan-speech-routing-optimization.md`).

## Gotchas

- **The watcher once died silently** on a mode-0700 folder the container
  could not read, and the Files tab served a frozen snapshot. Unreadable
  folders are now skipped, and a dying watcher logs
  `bridge.files.watch.failed` and keeps serving.
- **Folder paths are the machine's own.** Each bridge mounts its roots at the
  same paths; there is no shared filesystem between bridges.
- `fs.listDir` on the gateway lists folders only, inside the agent workspace,
  so the bridge lists files itself.
- A non-dot secret file under a root (`credentials.json`) is listed by name.
  Add it to `IGNORED_NAMES` if one turns up.
