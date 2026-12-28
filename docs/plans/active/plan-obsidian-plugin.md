# Plan: an Obsidian plug-in client

Status: **active; slices 0-6 all merged, and only the community submission is
left** (reviewed 2026-12-01). The submission (6d) still waits for the public
repo, which is [[plan-open-source]] slice 9, the one slice of that plan still
open. The slices merged at 0.0.14 on 2026-10-23; the plug-in is at **0.0.21**
today, because later work shipped through it ([[plan-attachments]],
[[plan-audio-session-contention]], [[plan-client-diagnostics]] and
[[plan-obsidian-host-diagnostics]]), none of it from this plan's slices.
The desktop check of slice 0 has still not been run by hand; `npm run e2e` has
driven the desktop layout in real Obsidian since 2026-11-12, which was not
available when this plan was written. Testing:
`docs/plans/completed/plan-obsidian-testing.md`. Parent:
[[plan-open-source]]. Built on [[plan-shared-client]].

## Goal

Everything the web app does, inside Obsidian on desktop and mobile: voice
turns with the reply card; text turns, the transcript and past sessions;
skills for a turn; and "chat about this" from any note or selection. The
bridge stays the server; the plug-in is a second client of the same protocol,
in `clients/obsidian/`.

## Slices

| # | Slice | State |
| --- | --- | --- |
| 0 | Feasibility: connect, record, play a reply, on desktop and the iPhone | Done 0.0.2; iPhone passed, desktop check pending |
| 1 | Bridge: `BRIDGE_ALLOWED_ORIGINS`, `BRIDGE_VAULT_ROOT`; notes attach to a turn | Done 0.0.4 |
| 2 | Chat panel: text turns, the whole transcript, new session, past sessions | Done 0.0.10 |
| 3 | Voice polish: hint, caption, mic and voice toggles, restart on a stalled mic | Done 0.0.11 |
| 4 | Skills picker: a `SuggestModal`, `$name` chips locked with the turn | Done 0.0.11 |
| 5 | File context: "Chat about this", an open-note offer, selected text quoted | Done 0.0.12-0.0.14 |
| 6 | Polish: settings, theming, docs, `CUSTOMIZING.md`; then community submission | Done except the submission |

## Open questions

- **When the agent's machine has no copy of the vault**, should the plug-in
  send the note's text with the turn? That is a protocol change; path mapping
  came first.
- **Android:** `http://localhost` is not in the live bridge's
  `BRIDGE_ALLOWED_ORIGINS`; add it when there is a device to test.
- **Root cause of the stalled mic** (iOS keeping the audio element's playback
  session?) is unproved. The phone check's step 3 fails on any stall.
  **Answered 2026-11-30:** the suspicion was right in kind. Playback inside the
  capture window empties the track, and moving the unlock off the talk tap fixed
  it on the phone ([[plan-audio-session-contention]]). The separate
  background-return stall is still open in `docs/tech-debt.md`.

## Decision log

- 2026-10-22: **Slices 5 and 6 together, without the submission** (user):
  the community list needs a public repo. The open note is an *offer* ("Add
  *note*"), never attached by itself. Selected text is quoted under the next
  typed question (cut at 4000 characters) with no protocol change; a spoken
  turn has no text, so the quote waits. The bridge URL applies once typing
  stops. After the phone run of 0.0.12, long note names lose their middle past
  32 characters, and a setting opens the panel as a tab (full screen on a
  phone). A test fails on any colour in `styles.css` that is not a theme
  variable.
- 2026-10-22: **Slices 3 and 4 together** (user). On `mic_stalled` the
  plug-in restarts its client, puts the turn's skills and notes back in the
  tray, and says so in a Notice. Evidence: two ~1 KB recordings in 3 s after a
  reply had played, with the app never hidden; a fresh client recorded fine.
- 2026-10-22: **Slice 2.** `pastViewModel` is reused from `web/past_view.js`
  (alias `jarvis-past-view`), not rewritten. The newest turn is first, under
  the text box.
- 2026-10-22: **Slice 1, vault paths.** The bridge names the vault's folder
  rather than mapping paths: `BRIDGE_VAULT_ROOT` (in `bridge/file_roots.py`)
  must lie inside a Files root and goes to the client as `hello.ack`
  `vault_root`. `vaultPath` (`web/core/vault.js`) joins a vault-relative path
  onto it, refusing `..`, `.`, empty and absolute parts. The joined path goes
  into `context.files` like a Files tab pick, so `FileTrees.resolve` still
  decides what reaches the agent. Older clients ignore the field: no version
  bump. The readiness re-ack omits it, so the core keeps it per connection.
- 2026-10-22: **Missed replies, fixed in the core (0.0.3).** The user chose
  native UI over embedding the page. On the iPhone a reply that reached
  Obsidian in the background started playing, counted as heard, and was then
  suspended: no Play reply on return. The page escapes this by reloading; a
  plug-in cannot. `controller.setHostVisible(visible)`
  (`playback_controls.js`): playback that starts while hidden is not heard,
  hiding mid-reply stops it, and the rest of that turn's audio is held
  (`web.app.reply.held`) until the reply card asks for a replay. The page does
  not call it yet. Passed on the iPhone: `bridge.reply.replayed`, 6 segments.
- 2026-10-22: **iPhone test passed** for connect, text and voice: origin
  `capacitor://localhost`, recorder `audio/mp4`, Ogg/Opus played. The mic and
  Ogg/Opus risks are settled for iOS.
- 2026-10-21: **The origin allow-list moved into slice 0.** The bridge refused
  any `/ws` whose `Origin` was not its own host. `BRIDGE_ALLOWED_ORIGINS`
  (exact `scheme://host[:port]`, no wildcards, `bridge/origins.py`) is
  opt-in; the tailnet user check still applies. Every plug-in in a vault
  shares Obsidian's origin; plug-ins already have full vault access, so this
  is accepted.
- 2026-10-21: **TypeScript for the shell.** The core stays plain JS;
  `src/core.d.ts` declares the part the plug-in uses, and esbuild bundles the
  core into `main.js`. History reads go through Obsidian's `requestUrl`, since
  the bridge sends no CORS headers.
- 2026-10-21: **Installed through BRAT** from a private GitHub pre-release
  (`npm run release`); copying files into `.obsidian` by hand on iOS did not
  work. BRAT reads `manifest.json` from the release assets.
- 2026-10-19: Created. The user prefers a portable plug-in to forking an
  editor ([[plan-open-source]], "Clients").

## Gotchas

- **On a phone, a long press shows the system menu, not Obsidian's**: put
  onprem-jarvis commands on Obsidian's toolbar (each has an icon).
- **BRAT:** choose Latest version when adding, or the install is frozen.
- **Obsidian's mobile toolbar covers the panel's foot**, and the keyboard
  covered the text box; the tray and text box sit under the main button.
- `player.unlock.failed` (`AbortError`) can appear up to three times before
  `unlock.succeeded`; playback is unaffected.
- Community review takes weeks and network use must be disclosed; BRAT works
  at once.
