# onprem-jarvis for Obsidian

A side panel that talks to your onprem-jarvis bridge, inside Obsidian on desktop and
mobile: voice and text turns, spoken replies, the whole conversation and past
sessions, skills, and notes or selected text as context. It is a second shell
around the shared client core (`web/core/`), so it speaks the same protocol as
the web page. Plan: `docs/plans/active/plan-obsidian-plugin.md`.

## Using it

Open the panel from the mic ribbon icon or **OnPrem Jarvis: Open panel**.

| To | Do |
| --- | --- |
| Talk | **Start talking**, speak, **Done talking**. The reply is spoken and written. **Interrupt** stops it |
| Type | The text box under the tray |
| Hear a reply you missed | **Play reply** on the reply card; it waits there if Obsidian was in the background |
| Mute the mic, or turn the voice off | The two buttons beside the main one; both are remembered |
| Ask about a note | A note's menu › **Chat about this with Jarvis**, or **OnPrem Jarvis: Chat about this note**: the note goes in the tray and the cursor in the text box |
| Ask about part of a note | Select it, then **OnPrem Jarvis: Chat about the selected text** (command palette), or the editor's right-click menu › **Chat about this selection with Jarvis** on a computer. The passage is quoted under your next typed question, and the note goes in the tray |
| Add the open note | The **Add *note*** button by the tray |
| Add a note or folder without asking yet | Its menu › **Add to Jarvis's next turn**, or **OnPrem Jarvis: Add this note to the next turn** |
| Use a skill | **Add a skill**, or **OnPrem Jarvis: Add a skill to the next turn** |
| Attach a file of any kind | **Attach a file** by the tray, or paste or drop one into the panel. It is copied to the bridge and goes with your next message. Shown only if the bridge has an attachment store |
| Start over | **New session** (asks first), or **OnPrem Jarvis: New session**. **Past sessions** lists the earlier ones |

A quote goes only with a typed message: a spoken turn has no text to carry it.

**On a phone,** a long press shows the phone's own menu, not Obsidian's, so
put the commands you use on Obsidian's toolbar (the bar above the keyboard):
Settings › Toolbar › Manage toolbar options › add **OnPrem Jarvis: Chat about the
selected text** (and any other onprem-jarvis command). Each has its own icon.

## Settings

Making the plug-in your own (where the panel lives, toolbar buttons, hotkeys,
a CSS snippet): **[CUSTOMIZING.md](CUSTOMIZING.md)**.

Settings › onprem-jarvis:

- **Bridge URL**: the bridge's `https://…ts.net` address. It is checked as
  you type, and the panel reconnects when you stop.
- **Connection**: what the panel says now, and a **Reconnect** button.
- **Open the panel in**: the right sidebar, or a tab. A tab fills the
  screen on a phone; on a computer it sits beside your notes, and can be
  dragged into its own window.
- **Assistant's name**: what the panel calls the assistant (default Jarvis).
- **Show the device check**: lists what the device can do (mic, recorder
  formats, Ogg/Opus playback, origin) at the panel's foot, for trying a new
  device.

## What it sends over the network

Only to the bridge URL you set, which should be your own bridge on your
tailnet:

- your recorded voice, and the text you type, for each turn;
- the paths of the notes and folders you attach (on the bridge's machine),
  and any passage you quote;
- the skills you pick;
- diagnostic log events (timings, sizes, counts, error codes; the bridge
  takes only a fixed list of fields, none of them audio or text),
  which the bridge writes to its log.

### What the log says about this host

A phone has no console, so the bridge's log is the only place a fault shows.
`web/core` logs every shared control the moment it is used (`web.ui.*`), and
it cannot see Obsidian at all. Everything about the host goes out as
`web.host.*`, which the bridge accepts by prefix:

| Event | Fires when | Fields |
| --- | --- | --- |
| `host.plugin.loaded` | the plug-in finished loading | `ms` it took |
| `host.plugin.unloaded` | it unloaded | `open`: panels open |
| `host.panel.opened` | the panel opened | `mode`: `sidebar` or `tab` |
| `host.panel.closed` | it closed | `ms` it was open |
| `host.device.probed` | the panel was built | `mime`: best recorder format · `state`: Ogg/Opus playback · `outcome` |
| `host.command.invoked` | any of the commands ran | `action`: the command's id |
| `host.ribbon.tapped` | the mic ribbon icon | — |
| `host.menu.invoked` | a note's or the editor's menu | `action`: the item · `mode`: `file` or `editor` |
| `host.note.attached` | a note or folder offered to a turn | `action`: where from · `mode`: `path`, `upload` or `none` · `outcome`: `ok`, `already`, `refused`, `not_ready` |
| `host.quote.added` | a selection kept for your next message | `chars` |
| `host.quote.cleared` | it went with a message, or you removed it | `action`: `sent` or `removed` |
| `host.paste.received` | files pasted into the panel | `files`, `bytes`, `mime` |
| `host.drop.received` | files dropped on it | `files`, `bytes`, `mime` |
| `host.keyboard.shown` / `.hidden` | the phone's keyboard moved the layout | — |
| `host.audio.restarted` | the panel started afresh after a stalled recording | `code`, `files`, `skills` restored |
| `host.request.failed` | a bridge request failed | `outcome`, `code`: the status · `ms`, `error`: its kind |
| `host.storage.failed` | the vault's local storage threw | `action`: `read` or `write` · `error` |
| `host.log.dropped` | host lines were lost waiting for a connection | `chunks` lost |

Counts, sizes, flags and our own ids only: no note title or path, no selected
or pasted text, no file or skill name, no session key, no setting. A host line
logged before the panel has a connection waits for one (`src/host_log.ts`),
because the plug-in loads long before a socket is open; past 50 waiting lines
the earliest are kept and the rest are counted. Which Obsidian and which OS
this is travels once per connection, in the `hello` frame, not on every line.

It reads the vault only for the notes you attach or quote from, and sends
their paths, not their contents: the agent reads them from the bridge's copy
of the vault. Nothing goes to any other server.

## Build

```bash
cd clients/obsidian
npm ci            # pinned dev tools only; the plug-in has no runtime dependencies
npm run build     # main.js, with web/core bundled in
npm run check     # TypeScript, strict
npm test          # unit and snapshot tests
npm run test:update  # rewrite the snapshots, after reading their diff
```

How the plug-in is tested (unit and snapshot tests, e2e in real Obsidian,
the phone check, releasing), with the frameworks and their gotchas:
**[TESTING.md](TESTING.md)**.

```bash
npm run e2e          # real Obsidian, desktop and phone layout, against the stub bridge
npm run phone -- --steps   # the iPhone-only checklist; --since 30m reads the result from the bridge log
npm run release      # checks, e2e, version bump, GitHub pre-release for BRAT
```

## Let the bridge accept Obsidian

The bridge only accepts its own page's origin unless told otherwise. Add
Obsidian's to the bridge `.env` and restart the bridge:

```
BRIDGE_ALLOWED_ORIGINS=app://obsidian.md,capacitor://localhost
```

`app://obsidian.md` is desktop, `capacitor://localhost` is iOS, and
`http://localhost` is Android. The tailnet user check still applies: the
device must reach the bridge through `tailscale serve` as an allowed login.

To attach notes to a turn, also tell the bridge where its copy of the vault
is. It must be one of `BRIDGE_FILE_ROOTS` (`FILES_ROOT_*` in Docker) or a
folder inside one:

```
BRIDGE_VAULT_ROOT=$HOME/vaults/your-vault
```

Notes then reach the tray as chips (see Using it). The agent gets the path
on the bridge's machine. A note the bridge's
copy doesn't have yet (not synced) is dropped, and the bridge log shows
`bridge.turn.context.dropped`.

### A note's path, or a copy of it

A note can travel two ways, and the plug-in picks for you:

| | **As a path** | **As a copy** |
| --- | --- | --- |
| When | `BRIDGE_VAULT_ROOT` is set | it is not |
| The agent reads | the live file | a snapshot |
| It can edit the note | **yes** | no |
| Needs the bridge to have | your vault | an attachment store |

The path is better where it works, which is why it is preferred: asking
Jarvis to tidy a note only does anything if it can write to the real one.
Without `BRIDGE_VAULT_ROOT` the plug-in sends a copy instead, which is what
lets it work against a bridge on another machine — something it could not do
at all before. A chip's tooltip says which it is, and a folder can only go as
a path: there is nothing to copy.

Any other file — from your computer, your photo library, or the clipboard —
is always a copy. That needs `BRIDGE_ATTACHMENT_ROOT` on the bridge; without
it the **Attach a file** button does not appear.

### From the iOS share sheet

**This plug-in cannot be a share target itself.** The share sheet lists app
extensions, which live in the host app's own binary, so only Obsidian could
offer one. What a plug-in can answer is a URL — and Shortcuts can both take a
share and open a URL, so one Shortcut bridges the two. Build it once:

1. Shortcuts › **+** › **Add Action** › search **Receive** and set
   *Receive **Files** and **Images** from **Share Sheet***.
2. Add **Save File**. Turn *Ask Where to Save* **off** and pick a folder
   inside your vault, e.g. `Obsidian/your-vault/Attachments`. (The vault must
   be in iCloud Drive or *On My iPhone* for Shortcuts to see it.)
3. Add **Open URLs** with:

   ```
   obsidian://onprem-jarvis-attach?vault=YOUR-VAULT&folder=Attachments
   ```

4. Name it *Send to Jarvis*, and in its settings turn **Show in Share Sheet**
   on.

Then: share anything › **Send to Jarvis**. Obsidian opens, the panel opens
with the file in the tray, and the cursor is in the text box.

`folder=` means *the newest file directly in there*, which is what keeps the
Shortcut to two actions — it never has to put the file's own name into the
URL. Use `file=Attachments/exact-name.pdf` instead if you would rather name
one. Either way the path is checked before anything is read: a link is from
outside Obsidian, and a vault path cannot climb out of the vault.

**On a desktop** the same URL works; the share sheet is the iOS part.

**Not verified on iOS.** `share.ts` and the URL handler are unit tested, and
the URL works on a desktop, but nobody has run the full chain through
Shortcuts. It was a step of `npm run phone` until 2026-11-16 and was parked
(`docs/plans/parked/plan-ios-share-sheet-check.md`). Everything it does,
**Attach a file** and the file menu's *Add to Jarvis's next turn* also do, at
the cost of opening Obsidian first.

## Install

### With BRAT (recommended, desktop and iPhone)

BRAT installs the plug-in straight from a GitHub repository's releases and
updates it when a new one is published.

1. If you are installing from your own fork and it is not public, create a
   fine-grained GitHub token scoped to that one repository,
   **Contents: Read-only**, with an expiry. A public repository needs no
   token; skip to step 2.
2. In Obsidian: Community plugins › Browse › install and enable **BRAT**.
3. BRAT's settings › GitHub Personal Access Token: paste the token, if you
   made one.
4. Command palette › **BRAT: Add a beta plugin for testing** ›
   `<owner>/<repo>`, and choose **Latest version** in the version
   list. Picking a numbered version freezes the install: BRAT then skips it
   on every update ("frozen, not updating"). To fix a frozen install, remove
   it from BRAT's settings list and add it again with Latest version.
5. Community plugins › enable **onprem-jarvis**.
6. BRAT's settings › turn on **Auto-update plugins at startup**. Each new
   release then installs the next time Obsidian opens; nothing to tap.

To publish a new version, commit, then `npm run release`
([TESTING.md](TESTING.md) § Releasing).

### By hand

`npm run package` builds `dist/onprem-jarvis-voice/`: `main.js`, `manifest.json`,
`styles.css` and `install.sh`. Send it to a device with Taildrop:

```bash
cd dist/onprem-jarvis-voice
tailscale file cp main.js manifest.json styles.css install.sh <device>:
```

**Mac or Linux:** from the folder the files landed in (e.g. `~/Downloads`),
run `sh install.sh`. It lists the vaults Obsidian knows and copies the
plug-in into the one you pick (or pass a vault path). Re-run it to update.

**iPhone:** Taildropped files land in Files › On My iPhone › Tailscale. Files
hides `.obsidian`, so a Shortcut does the copy. Build it once in Shortcuts:

1. For each of `main.js`, `manifest.json`, `styles.css`:
   - **Get File**: Service Files, the Tailscale folder, path `<name>`, *Error
     If Not Found* on.
   - **Save File**: *Ask Where to Save* off, the vault's folder (On My iPhone ›
     Obsidian › *vault*, or iCloud Drive › Obsidian › *vault*), Subpath
     `.obsidian/plugins/onprem-jarvis-voice/<name>`, *Overwrite If File Exists* on.
2. Run it, then force-quit and reopen Obsidian.

Then in Obsidian: Settings › Community plugins › turn on **onprem-jarvis** (turn off
Restricted mode first if it is on). Set **Bridge URL** in Settings › onprem-jarvis to
the bridge's `https://…ts.net` address, and open the panel from the mic ribbon
icon or the command **OnPrem Jarvis: Open panel**. It says **Ready** once connected;
if it doesn't, look for `bridge.server.origin.rejected` in the bridge log for
the origin to allow.
