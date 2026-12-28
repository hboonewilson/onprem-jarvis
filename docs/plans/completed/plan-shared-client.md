# Plan: a shared client package

Status: **done** (2026-10-20), merged (`2f34a4a`). Parent:
[[plan-open-source]]. Used by [[plan-obsidian-plugin]].
The real-browser and phone check of the rebuilt page is not recorded here;
the page has been in daily use since.

## Goal

Every front end (the web page, the Obsidian plug-in, any later one) is a thin
shell around one client core that speaks the protocol and holds the turn
state, mic and playback.

## What shipped

| Piece | Where |
| --- | --- |
| The core, with `createClient` (bridge URL + platform in, client out) | `web/core/`, `web/core/client.js` |
| The main control's decision (talk, send, interrupt, replay), shared by every shell | `voicePhase`, `mainAction`, `replayableReply` in `web/core/voice.js` |
| The page as the first shell | `web/main.js` |
| A minimal second shell | `web/core/example/` |
| The core's API | `web/core/README.md` |
| The protocol as a public contract | `docs/design/design-client-protocol.md` |
| A boundary test: the core imports only itself and uses no host global | `tests/unit/web/core/boundary.test.mjs` |

Exit test (2026-10-20): every web test (476 before, 496 after), `smoke.mjs`,
and `tests/unit/web/stub/minimal_shell.mjs` running a text turn on the public
API only.

## Decision log

- **The core lives in `web/core/`, not `clients/core/`.** The bridge serves
  `web/` as static files and the Docker image copies only `web/`, so the page
  imports the core with no build step and no deploy change. A bundling shell
  imports it from there too.
- **The controller and its control mixins are core**: every client needs the
  turn orchestration.
- **`meter.js` stays in the shell.** It draws the page's waveform.
- **The assistant's name is an option** (`name`); only the web page gets it
  from the bridge, in the page title.
- **Types for TypeScript shells** are declared by the shell, not shipped by
  the core: the plug-in has `clients/obsidian/src/core.d.ts`.
- Not done, on purpose: a framework, a TypeScript migration, npm publication.
