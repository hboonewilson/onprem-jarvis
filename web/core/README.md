# web/core — the client core

Everything an onprem-jarvis client does except drawing it: the protocol, the turn
state, the mic, playback, history and the context tray. A **shell** (the web
page in `web/`, an editor plug-in, a script) supplies where the bridge is and
the host's APIs, draws `controller.state`, and calls the controller from its
controls. The bridge protocol it speaks is `docs/design/design-client-protocol.md`.

Rules (`ARCHITECTURE.md` §5):

- Plain ES modules, no framework, no build step, no npm dependencies.
- **No DOM, `window` or `location`.** Every host API comes in through the
  `platform` object. `tests/unit/web/core/boundary.test.mjs` enforces it, and
  that the core imports nothing outside this folder.
- **Shells import `index.js` only.** The files behind it may change.

Standard globals the core does use, present in browsers, Electron, Capacitor
and Node 22: `URL`, `Blob`, `TextEncoder`, `TextDecoder`, `crypto.subtle`
(the Files tab's tree hash), `JSON`, `Date`.

## Start a client

```js
import { browserPlatform, createClient } from "./core/index.js";

const client = createClient({
  bridgeUrl: "https://bridge.example.ts.net", // the page uses location.origin
  platform: browserPlatform(window),
  name: "Jarvis",
  onState: (state) => draw(state),
});
// …wire your controls to client.controller…
client.start(); // hands over the starting state once, then connects
```

`web/core/example/minimal.html` is a whole working shell in a few dozen lines:
a text box, a Send button and the reply. Open it on a bridge at
`/core/example/minimal.html`, or run it headless with
`node tests/unit/web/stub/minimal_shell.mjs`.

### `createClient(options)`

| Option | Required | What |
| --- | --- | --- |
| `bridgeUrl` | yes | The bridge's `http(s)://host[:port]`. The socket is `ws(s)://…/ws`; the history API is `…/api/…` |
| `platform` | yes | The host's APIs, below |
| `onState(state)` | yes | Called after every change with the whole state. Draw it |
| `name` | no | What to call the assistant (the bridge's name); default `Jarvis` |
| `page` | no | `{hides}`, a live count of times the host went to the background, logged with each turn |
| `onStale(peerVersion)` | no | The bridge speaks another protocol version. The page reloads if the bridge is newer |
| `onSegment(segment, player)` | no | A reply segment started playing (the page drives its waveform from it) |

Returns `{controller, transport, player, mic, log, start(), close()}`. Nothing
is dispatched or connected until `start()`, so `onState` may use things the
shell builds after `createClient` returns. `close()` disconnects for good.
`log(level, event, fields)` writes to the console and ships warnings and turn
milestones to the bridge log.

### The platform

`browserPlatform(window)` builds it from a browser. A host with different HTTP
or storage spreads it and replaces those members:

```js
const platform = { ...browserPlatform(window), fetch: viaRequestUrl, storage: undefined };
```

| Member | What |
| --- | --- |
| `createSocket(url)` | A `WebSocket` |
| `setTimer(fn, ms)`, `clearTimer(id)` | Timers |
| `now()` | A clock in ms (`performance.now()`) |
| `fetch(url, init)` | Resolves `{ok, status, json()}`. `init` has `cache` and `credentials`, which a non-browser HTTP function may ignore |
| `getUserMedia(constraints)` | Optional. Without it a voice turn fails with the mic error, and text still works |
| `createRecorder(stream)` | A `MediaRecorder` |
| `createAudio(url?)` | An audio element: `play()`, `pause()`, `src`, `volume`, `muted`, `playbackRate`, `defaultPlaybackRate`, `preservesPitch`, `onended` |
| `createObjectURL(blob)`, `revokeObjectURL(url)` | Blob URLs for reply audio |
| `randomUUID()` | A new turn id |
| `storage` | Optional `Storage` (`getItem`, `setItem`) for volume, mic mute and the last reply heard. The page uses `sessionStorage` |
| `console` | `{debug, info, warn, error}`, for JSON log lines |
| `identity` | Optional. Which client this is, for `hello` (`identity.js`). `browserPlatform` fills in the web page's; another host replaces it |

## The controller

`client.controller`, a `Controller` (`controller.js`). Its methods are what a
shell's controls call:

| Area | Methods |
| --- | --- |
| Talk | `tapMain()` (the one main control: talk, send, interrupt or play reply, from `mainAction`), `tapMic()`, `interrupt()`, `abort()` |
| Type | `sendText(text)` |
| Voice | `setVolume(0–100)`, `toggleVoice()`, `toggleMicMute()`, `playLastReply()` (the reply card), `replayReply()` |
| Host | `setHostVisible(visible)`: the host app went to the background or came back. Hidden mid-reply, the reply stops and is held for the reply card. A shell that cannot reload on return (a plug-in) must call it |
| Session | `endSession()`, `togglePast()`, `viewSession(key)`, `toggleTranscript()` |
| Skills | `requestSkills()`, `toggleSkill(name)`, `removeSkill(name)`, `filterContext(text)` |
| Files | `showTab("skills"\|"files")`, `syncFiles(root, {fresh})`, `pickRoot(root)`, `toggleFolder(path)`, `toggleFile(path)`, `removeFile(path)` |
| Tray | `clearTray()`, `toggleSidebar()`, `toggleSidebarSheet()`, `toggleSheet()` |

Anything that may start audio (`tapMain`, `tapMic`, `sendText`,
`playLastReply`) unlocks the audio element first, so call it **inside the
user's tap**, before any `await`. iOS refuses to play otherwise.

### User actions are logged here, once

Thirteen of those methods log one event each at `info`, and nothing else logs
a tap. Eleven are `web.ui.*`, which means **the user did this**. Two are not,
and the names say so: `requestSkills` also runs on connecting, so a
`web.ui.*` name would be a claim about a tap that may not have happened, and
`setHostVisible` is the host reporting that it was backgrounded. A shell wires a control to a controller method, so logging at that
boundary cannot be forgotten, and both clients can then be read with one
instrument. A tap logged in a shell would mean two names and two field sets
for the same tap, which drift apart.

| Method | Event | Fields |
| --- | --- | --- |
| `tapMain()` | `web.ui.main.tapped` | `action` (`talk`, `send`, `interrupt`, `replay`), `disabled`, `turn` |
| `toggleMicMute()` | `web.ui.mic.mute.toggled` | `app_muted` |
| `toggleVoice()` | `web.ui.voice.toggled` | `volume` |
| `sendText(text)` | `web.ui.text.sent` | `chars` |
| `attachFile(file)` | `web.ui.file.attached` | `bytes` |
| `toggleSkill(name)` | `web.ui.skill.toggled` | `skills` (the tray's count) |
| `toggleFile(path)` | `web.ui.note.toggled` | `files` (the tray's count) |
| `playLastReply()` | `web.ui.reply.replayed` | `turn` |
| `endSession()` | `web.ui.session.ended` | `turn` |
| `togglePast()` | `web.ui.past.toggled` | `open` (after the tap) |
| `viewSession(key)` | `web.ui.past.session.viewed` | none |
| `requestSkills()` | `web.app.skills.requested` | none |
| `setHostVisible(v)` | `web.host.visibility.changed` | `visible` |

Two rules hold for all of them:

- **They record the action, not the outcome.** A tap that was refused still
  logs, which is why `web.ui.main.tapped` carries `disabled`. The existing
  `web.app.*` events record what came of it. A tap that did nothing is the
  thing a bridge log could not show before.
- **Scalars only, and no user content.** Sizes and counts, never a file name,
  a note's path, a skill's name, a session key or any typed text
  (`SHIPPED_FIELDS` in `diagnostics.js` drops anything else anyway).

A new control adds a new `web.ui.*` event in the same place. **Nothing in the
runtime needs changing** — `diagnostics.js` ships `web.ui.*` and `web.host.*`
by prefix, so the event reaches the bridge log on its own.

Two documents do need changing, and a test fails until they are:

- **The event table above.** `tests/unit/test_doc_events.py` reads every
  `web.ui.*` and `web.host.*` name logged under `web/core/` and fails unless
  each is a row here. The reason is the quiet failure: a reader debugging a
  phone turn greps this table, does not find the event, and concludes it was
  never logged. It was in the log all along.
- **`clients/obsidian/test/host_events.test.ts`**, for a `web.host.*` name
  only. The same gate holds that list in both directions, because the fixture
  drives each event through the real `toClientLog` and proves no field is
  silently dropped.

An earlier version of this paragraph said a new event "needs no entry in a
list". That was true until the gate existed, and the gate exists because
three hand-kept places had already drifted apart.

Field names are hand-kept too, and must match `ALLOWED_FIELDS` in
`onprem_jarvis/bridge/client_log.py` (a test asserts it). Host-specific facts
— the plug-in's version, its panel mode — are the shell's, and are logged by
the shell under `web.host.*`.

**Which client sent an event is not a field.** It travels once per connection
in `hello` (`identity.js`, protocol v12) and the bridge stamps it on every
`bridge.client.*` line. A field per event would spend one of the twelve slots,
and `web.mic.recording.stopped` already spends eight of them. A shell says
who it is through `platform.identity`; `browserPlatform` fills in the web
page's, and a plug-in replaces it.

## The state

`controller.state` is a plain object from the reducer in `state.js`; never
change it, only read it. What a shell usually reads:

| Field | What |
| --- | --- |
| `connection` | `connecting`, `open`, `reconnecting` or `closed` |
| `ready` | The bridge can serve a turn |
| `turn`, `answered`, `phase`, `label` | The turn in flight, whether its text is in, and its progress |
| `recording`, `speaking`, `micMuted`, `volume`, `volumeControl` | Mic and voice |
| `entries` | The transcript: `{id, turn, role: "user"\|"agent", text, skills, files, pending, interrupted}` |
| `error` | `{code, message, retryable}` or null |
| `lastReply`, `heardTurn` | The latest reply, and the last one this client played while visible |
| `hostHidden` | The host app is in the background (`setHostVisible`) |
| `skills`, `tray`, `files`, `trayFiles`, `tab` | The context tray |
| `capabilities` | `{skills, files}`: what the backend declares in `hello.ack`. A shell hides the affordances for anything not declared; both are assumed until a bridge says otherwise |
| `vaultRoot` | The Obsidian vault's folder on the agent's machine, from `hello.ack`; null without one |
| `past` | Past sessions and the one being read |
| `name` | The assistant's name |

Derived, so every shell agrees:

- `voicePhase(state)`: one of `VOICE_PHASES` (`offline`, `starting`,
  `listening`, `reply_blocked`, `speaking`, `preparing`, `thinking`, `muted`,
  `missed`, `ready`). The shell picks the words for each.
- `mainAction(state)`: `{action: "talk"|"send"|"interrupt"|"replay", disabled}`.
- `replayableReply(state)`: the latest reply if it can be played again now,
  with `missed` if this client never played it.
- `vaultPath(state.vaultRoot, relative, {folder})`: the path the agent reads
  for a vault-relative note or folder, for `controller.toggleFile`; null when
  there is no vault or the path could leave it.

The text box asks the same two questions in both shells, so it asks here:

- `autoGrow({contentHeight, lineHeight, extra, maxRows})`: the height to set
  and whether to scroll, for a box that grows to `MAX_COMPOSER_ROWS`.
- `sendKey(event, {touch})`: `"send"`, `"newline"` or `"ignore"` for a key
  press. `ignore` means an input method editor owns the key.
- `touchKeyboard(win)`: the user types on an on-screen keyboard, where Return
  must insert a newline because there is no Shift.

Attachments are files the bridge holds a copy of, as against `trayFiles`,
which are paths the agent already has:

- `controller.attachFile(file)`: offer a file-like `{name, size, slice()}`.
  Nothing is read until the bridge answers, so a file it will not take costs
  one frame.
- `controller.removeAttachment(ref)`, and `state.attachments`, each
  `{ref, id, name, bytes, status, sent, problem?}`.
- `attachmentProblem(file, attachments, {maxBytes})`: why a file cannot go in
  the tray, named, before any of it moves.

## Files

| File | Concern |
| --- | --- |
| `index.js` | The public API |
| `client.js` | `createClient`, `browserPlatform`, `bridgeEndpoints` |
| `controller.js` | `Controller`: turn orchestration and every control |
| `context_controls.js`, `files_controls.js`, `past_controls.js`, `playback_controls.js` | The controller's tray, Files, history and reply-audio methods, mixed in |
| `errors.js` | The errors the controller raises itself |
| `voice.js` | The phase, the main action and the replayable reply, from state |
| `state.js` | Pure reducer: connection, readiness, turn, phase, transcript, error, speaking, mic mute, volume |
| `context.js`, `files_state.js`, `past_state.js` | The tray's, the Files tab's and the history's state, merged into `state.js` |
| `vault.js` | Vault-relative paths to the agent's paths (`vaultPath`) |
| `composer.js` | The text box's height and what an `Enter` press means |
| `attachments.js` | The tray's uploads: their state, the local size and count check, and which are ready for a turn |
| `attachment_controls.js` | The controller's upload methods: offer a file, send its bytes once the bridge issues an id, and fail one the connection dropped |
| `files.js` | JSON Patch application, the tree hash (matches `onprem_jarvis.bridge.file_scan`), and the rows to show |
| `wire.js` | Frame encoding and validation; mirrors `onprem_jarvis.protocol` |
| `transport.js` | WebSocket client: hello, heartbeat watchdog, reconnect with capped backoff |
| `history.js` | The history API: fetches, checks, and turns into transcript entries |
| `mic.js` | Tap-to-talk capture; the MIME type the recorder produced; stalled recordings |
| `level.js` | What the mic stream itself carries, as `peak` and `rms` in thousandths of full scale, so a dead stream can be told from a recorder that dropped good audio |
| `player.js` | Complete-reply buffering, then ordered segments through one tap-unlocked element at 1.25×; replay; volume |
| `saved.js` | Volume, mic mute and the last reply heard, kept in `platform.storage` |
| `diagnostics.js` | Which log events ship to the bridge log, with which fields: `web.ui.*` and `web.host.*` by prefix, plus `MILESTONES` |
| `identity.js` | Which client this is, for `hello`: the client's name and a coarse platform, never anything that names the person |
| `example/` | The minimal shell |

Tests are in `tests/unit/web/core/`. The page's own README (`web/README.md`)
has the commands.
