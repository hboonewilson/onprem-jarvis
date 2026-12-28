# Plan: the composer is a real text box

Status: **done, all four slices** (2026-11-12). Sibling:
[[plan-attachments]], which hangs its chips and drop zone off this composer
and so lands after it.

## Goal

Type more than one line. The box starts one line tall, grows as you type,
stops growing at a readable maximum and scrolls after that, and the text that
leaves it keeps its newlines.

## Why it does not work now

Both clients use a single-line element, and an `<input type="text">` cannot
hold a `\n` at all:

- `web/index.html:253` — `<input id="composer-text" type="text">`
- `clients/obsidian/src/view.ts:289` — `form.createEl("input", { type: "text" })`

Nothing downstream is at fault, which is why this is a small change:
`controller.sendText` trims only the ends (`web/core/controller.js:124`),
`MAX_TURN_TEXT` is 32 KiB of characters, the bridge forwards `text`
untouched, and both transcripts already render newlines (`white-space:
pre-wrap` in `web/styles.css:320` and `clients/obsidian/styles.css:196`). The
element is the whole bug.

## The keyboard contract

Decided with the user, 2026-11-12. It is what Telegram, Slack and desktop
iMessage do:

| | Enter | Shift+Enter |
| --- | --- | --- |
| Pointer device | send | newline |
| Touch device | newline | newline |

A phone's on-screen Return **must** insert a newline: there is no Shift there,
so sending on Return would make a second line untypable. The Send button is
always the way to send, and on a phone it is the only way. Touch is decided by
the same `browserPlatform(win)` the mic and the probe already use
(`web/core/index.js`, `clients/obsidian/src/platform.ts`), not by screen width.

Also required, and each one gets a test:

- **IME composition never sends.** `KeyboardEvent.isComposing` (and
  `keyCode === 229`) means a Japanese, Chinese or Korean input is mid-word and
  Enter is committing it, not submitting a message.
- **Growth is bounded.** One line tall at rest, growing to `MAX_ROWS` (8),
  then `overflow-y: auto`. On a phone the cap is smaller, so the keyboard and
  the transcript both stay visible.
- **Emptying the box shrinks it back**, including after a send and after an
  undo.
- **Height is written through CSSOM** (`el.style.height = …`), which the CSP
  permits. Only an inline `style=` attribute in markup is blocked, which is
  what the waveform hit in slice 7 — a distinction the browser test pins.
- `.composer-row` becomes `align-items: flex-end`, so the paperclip and send
  buttons stay level with the box's last line as it grows.

## Slices

| # | Slice | Where |
| --- | --- | --- |
| 1 | `autoGrow`: the pure sizing model, and `sendKey`: the pure key decision | `web/core/composer.js` (new), shared by both clients |
| 2 | The page's composer becomes a `<textarea>` and uses them | `web/index.html`, `web/main.js`, `web/styles.css` |
| 3 | The plug-in's composer likewise | `clients/obsidian/src/view.ts`, `clients/obsidian/styles.css` |
| 4 | Browser e2e: a two-line message survives the round trip | `tests/browser/composer.test.mjs` (new) |

All four are done.

Slice 1 is the point of the structure: the two decisions worth testing are
both pure. `autoGrow({ scrollHeight, lineHeight, maxRows })` returns a height
and whether to scroll, with no DOM; `sendKey(event, { touch })` returns
`"send" | "newline" | "ignore"`. The hosts only read a `scrollHeight` and
apply the answer, so both clients share one tested model instead of two
hand-rolled listeners.

## Tests

- **`tests/unit/web/core/composer.test.mjs`** — `autoGrow` at rest, growing,
  at the cap, past the cap, and back to empty; `sendKey` for Enter,
  Shift+Enter, Enter while composing, `keyCode` 229, Cmd/Ctrl+Enter, and
  every case again with `touch: true`.
- **`clients/obsidian/test/panel.test.ts`** — the snapshot grows a row; the
  plug-in's form is a textarea (a styles/DOM test, as `styles.test.ts` pins
  colours today).
- **`tests/browser/composer.test.mjs`** — real Chromium: type `a`,
  Shift+Enter, `b`, read the box's height grew, send, and assert the frame's
  `text` is `"a\nb"` and the transcript's entry renders two lines. Then the
  same with Enter alone and assert it sent on the first line. Console must
  stay clean, so a CSP violation from a style write fails the test.

An e2e that only checks the box got taller would pass with the newline
stripped anywhere between the keypress and the wire, so the assertion is on
the sent frame and on the rendered transcript, not on the element.

## Decision log

- 2026-11-12: **Enter sends, Shift+Enter inserts a newline, and touch
  devices send only from the button** (user). **The sizing and key decisions
  live in `web/core/`, not in either host**, because both clients have this
  bug and neither has a reason to answer it differently.

## What it cost, and what was found

Four commits, 21 new unit tests and 4 browser tests. Two findings worth
keeping:

- **The CSP refusal is real and the test proves it.** Writing the height as a
  `style` attribute instead of through the CSSOM makes all four browser tests
  fail, because the policy blocks a style attribute however it is set —
  `setAttribute("style", …)` included. The claim in the plan was not taken on
  trust.
- **The Obsidian e2e selected `.jarvis-form input`** in four places and would
  have failed on the new element. Changing the element changed its selectors;
  nothing warned, because that suite needs real Obsidian and cannot run on
  this machine.

`npm run e2e` **has now run** (2026-11-12): it is headless and works on this
ARM dev host, so the earlier claim that it needed a GUI machine was wrong and
untested. It found a real defect — in the test, not the code. The new case
pressed Enter and expected a message, which passes on the desktop run and
**fails under `emulateMobile`**, because on a phone Return must add a line
rather than send. That is the rule we chose, and the suite proved it is in
force in real Obsidian. The case now branches on `Platform.isMobile` and
asserts that Return does not *send*, rather than asserting a trailing
newline, which is Chrome's own default and not the plug-in's decision.

Still needs a human: the phone check (`npm run phone`) on the iPhone.
