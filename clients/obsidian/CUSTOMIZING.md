# Customizing onprem-jarvis in Obsidian

How to make the plug-in fit the way you work: where the panel lives, how you
reach its commands on a computer and on a phone, its settings, and its look.
Setting it up the first time (installing, the bridge URL, letting the bridge
accept Obsidian) is in the [README](README.md).

## Settings

Settings › onprem-jarvis:

| Setting | What it does | Default |
| --- | --- | --- |
| **Bridge URL** | Your bridge's address, e.g. `https://bridge.your-tailnet.ts.net`. Checked as you type; the panel reconnects once you stop | empty |
| **Connection** | What the panel says now ("Jarvis: Ready", or what is wrong), with a **Reconnect** button | |
| **Open the panel in** | **The right sidebar**, or **A tab**. Changing it moves an open panel at once | The right sidebar |
| **Assistant's name** | What the panel calls the assistant: "Friday: Ready" | Jarvis |
| **Show the device check** | Lists what the device can do (microphone, recording formats, Ogg/Opus playback, origin) at the panel's foot. Turn it on to try a new phone or computer | Off |

The voice settings live on the panel, not here: the **mic** button mutes the
microphone and the **speaker** button turns the spoken reply off and on. Both
are remembered on each device.

## Where the panel lives

- **The right sidebar** (the default) keeps the panel beside the note you are
  reading. On a phone it is a drawer: swipe in from the right edge, or tap the
  sidebar button.
- **A tab** fills the screen on a phone, which gives the conversation room.
  On a computer it opens beside your notes, where you can:
  - drag it to split the window (side by side, or above and below);
  - drag it out of the window, or right-click its tab › **Move to new
    window**, for a window of its own on a second screen;
  - pin it (right-click its tab › **Pin**) so opening notes doesn't replace it.
- On a computer you can also drag the panel's icon from the right sidebar to
  the left one.

Obsidian remembers where you put the panel when it restarts.

## Commands

Every command has an icon, so it can be a toolbar button on a phone or get a
hotkey on a computer.

| Command | Icon | What it does |
| --- | --- | --- |
| OnPrem Jarvis: Open panel | mic | Opens the panel where the settings say |
| OnPrem Jarvis: Chat about this note | speech bubble | Puts the open note in the tray and the cursor in the text box |
| OnPrem Jarvis: Chat about the selected text | quote | Quotes the selection under your next typed question, and puts its note in the tray |
| OnPrem Jarvis: Add this note to the next turn | paperclip | Puts the open note in the tray, without opening the text box |
| OnPrem Jarvis: Add a skill to the next turn | sparkles | Opens the list of the agent's skills to pick from |
| OnPrem Jarvis: New session | plus | Asks, then starts a fresh conversation (the old one stays in Past sessions) |

### On a phone: the toolbar

A long press in a note shows the phone's own menu (Cut, Copy, Paste), which
plug-ins cannot add to. Use Obsidian's toolbar, the bar above the keyboard:

1. Settings › **Toolbar** › **Manage toolbar options**.
2. Add the onprem-jarvis commands you use. **Chat about the selected text** and
   **Chat about this note** are the useful ones while editing.
3. Drag them up the list, so they show without scrolling the bar.

Then select a sentence and tap the quote button, and the panel opens with it.

### On a computer: hotkeys and menus

- Settings › **Hotkeys**, search "onprem-jarvis", and set a key for any command.
  For example, `Ctrl/Cmd + Shift + J` for Open panel and
  `Ctrl/Cmd + Shift + Q` for Chat about the selected text. Obsidian warns
  if a key is taken.
- A note's or folder's right-click menu (in the file list, or on its tab)
  has **Chat about this with Jarvis** and **Add to Jarvis's next turn**.
- Right-clicking selected text in the editor has **Chat about this
  selection with Jarvis**.
- The **mic** icon in the left ribbon opens the panel. Right-click the ribbon
  to hide it.

### From anywhere: the command palette

`Ctrl/Cmd + P` on a computer, or pull down in a note on a phone (Obsidian's
default pull-down action; Settings › Mobile changes it), then type "onprem-jarvis".

## Context for a turn

What goes in the tray goes with your next turn, spoken or typed, and then the
tray empties.

- **The open note** is offered as an **Add *note*** button by the tray. It is
  only offered: the plug-in never adds a note by itself.
- **Notes and folders** come from the commands and menus above. Up to 20 in
  one turn. A long name is shortened in the middle; hold the pointer over a
  chip (on a computer) for the whole path.
- **Skills**: up to 8, as `$name` chips.
- **A quoted selection** goes only with a typed message, since a spoken turn
  carries no text. It waits above the text box until then; its ✕ drops it.
  Selections over 4,000 characters are cut.

The agent reads the notes from the bridge's copy of the vault, so a note must
have synced to the bridge's machine first. If the agent says it can't find a
note, check your sync.

## The look: a CSS snippet

The panel takes its colours from your theme, so light, dark and community
themes already apply. To change more, add a CSS snippet:

1. Settings › **Appearance** › **CSS snippets** › the folder icon opens
   `.obsidian/snippets/`.
2. Create `onprem-jarvis.css` there, then turn it on in the same list.

Use your theme's variables (`var(--…)`) rather than fixed colours, so the
snippet works in both light and dark. Starting a rule with `.jarvis-view`
makes sure it wins over the plug-in's own. Examples:

```css
/* A bigger talk button, easier to hit while walking. */
.jarvis-main {
  min-height: 64px;
  font-size: var(--font-ui-large);
}

/* Hide the hint line under the status. */
.jarvis-hint {
  display: none;
}

/* Your messages in the accent colour. */
.jarvis-view .jarvis-user {
  background-color: var(--interactive-accent);
  color: var(--text-on-accent);
}

/* Show more of a long note name in a chip. */
.jarvis-chip {
  font-size: var(--font-ui-smaller);
}
```

The panel's parts, by class:

| Class | Part |
| --- | --- |
| `.jarvis-view` | The whole panel |
| `.jarvis-status`, `.jarvis-hint`, `.jarvis-caption` | The status line, the hint under it, the sentence being spoken |
| `.jarvis-main` (`.is-recording` while recording) | Start talking / Done talking / Interrupt |
| `.jarvis-mute`, `.onprem-jarvis-voice` (both also `.jarvis-toggle`; `.is-active` when muted, or the voice is off) | The mic-mute and voice buttons |
| `.jarvis-tray`, `.jarvis-chip` (`.jarvis-chip-skill`, `.jarvis-chip-file`, `.jarvis-chip-upload`) | The tray and its chips. An upload chip carries `data-status` (`offering`, `sending`, `stored`, `failed`) and a `--sent` percentage set from script |
| `.jarvis-offer`, `.jarvis-add-skill`, `.jarvis-attach` | The Add *note*, Add a skill and Attach a file buttons |
| `.jarvis-quote` | A selection waiting for the next typed message |
| `.jarvis-form`, `.jarvis-form textarea` | The text box and Send. The box's `height` is set from script as you type, so a `height` rule here is overridden; `max-height` is not |
| `.jarvis-card` (`.is-missed` if never heard) | The reply card |
| `.jarvis-header`, `.jarvis-new`, `.jarvis-past-toggle` | The transcript's header and its buttons |
| `.jarvis-past` | The past-sessions list |
| `.jarvis-entry`, `.jarvis-user`, `.jarvis-agent` | A message, yours or the assistant's |
| `.jarvis-probe` | The device check |

These names can change between versions; the snippet then simply stops
matching.

## On the bridge

Two things are set on the bridge, in its `.env`, not in Obsidian. Restart
the bridge after changing them:

- `BRIDGE_VAULT_ROOT`: where the bridge's copy of the vault is. Without it,
  notes can't be attached.
- `BRIDGE_ALLOWED_ORIGINS`: which apps may connect. Obsidian needs
  `app://obsidian.md` (computer) and `capacitor://localhost` (iPhone);
  Android would need `http://localhost`.

The agent's skills, and the voice the reply is spoken in, come from the
bridge and the agent behind it too.
