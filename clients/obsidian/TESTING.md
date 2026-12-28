# Testing the Obsidian plug-in

How the plug-in is tested, which frameworks do it, and how to add a test at
each layer. Read this before changing anything in `clients/obsidian/` or
`web/core/`. History and decisions: `docs/plans/completed/plan-obsidian-testing.md`.

The goal is that the user never has to bump a version, click through a build,
or describe what they saw. Everything that can be checked on the development
host is; the
iPhone gets one short checklist per slice, and the bridge's log reports how it
went.

## The layers

| Layer | Command (in `clients/obsidian/`) | Framework | Catches | Time |
| --- | --- | --- | --- | --- |
| Core state | `node --test 'tests/unit/web/**/*.test.mjs'` (repo root) | `node:test` | Reducer and controller logic shared with the web page | ~3 s |
| Plug-in unit + snapshots | `npm test` | `node:test`, esbuild, built-in snapshots | What the panel shows for any state; pure helpers | ~1 s |
| Types | `npm run check` | `tsc --strict` (src, test, e2e) | Type errors, including the e2e specs | ~5 s |
| E2E in real Obsidian | `npm run e2e` | WebdriverIO 9 + `wdio-obsidian-service` + Mocha, Xvfb | The plug-in loads; commands, menus, the panel's DOM, a turn against a bridge, phone layout | ~25 s (first run downloads ~800 MB) |
| iPhone | `npm run phone -- --steps`, then `npm run phone -- --since 30m` | The bridge's JSON log | iOS audio unlock, mic, backgrounding: what Linux cannot reproduce | the user's 5 minutes |

`scripts/check.sh` (repo root) runs everything but e2e and the phone: Python
(ruff, mypy, pytest), the web core, and the plug-in's `check` and `test`. The
pre-push hook (`.githooks/pre-push`, enabled with
`git config core.hooksPath .githooks`) runs it on every push. `npm run release`
runs `check.sh` and then `npm run e2e`.

## Unit and snapshot tests (`npm test`)

- Tests are `test/*.test.ts`. esbuild bundles each into `.test-build/` (aliasing
  `jarvis-core` to `web/core/index.js`, `jarvis-core-state` to
  `web/core/state.js` and `jarvis-past-view` to `web/past_view.js`), then
  `node --test` runs them. There is no Jest and no
  ts-node: this machine's Node has no TypeScript support, so everything
  TypeScript is bundled by esbuild before Node sees it.
- **Keep logic out of Obsidian.** Anything that decides something is a pure
  function in its own file (`panel.ts`, `reply_card.ts`, `attach.ts`,
  `quote.ts`, `skills.ts`, `settings.ts`, `share.ts`, `probe.ts`,
  `restart.ts`, `keyboard.ts`, `host_log.ts`); `view.ts`
  and `main.ts` only wire Obsidian to it. The `obsidian` package has no runtime,
  so a test cannot import a file that imports it.
- **The panel is `panel(state)`** (`src/panel.ts`): status line, main button,
  error, reply card, tray chips, entries. A UI change starts there, with a test.
- **Snapshots.** `test/panel.test.ts` drives the core's real reducer through
  scripted scenarios (`test/screen.ts`: `script(steps, panel)`) and snapshots
  the panel after every step as plain text in `test/snapshots/`. Read the diff
  when one fails; if the new screen is right, `npm run test:update` and commit
  the snapshot with the change. A missing snapshot fails; it is never written
  silently.
- **Table-driven cases** carry a `description` that names the behaviour, so a
  failure says what broke (`test/version.test.ts`, `test/phone.test.ts`).
- **See it fail first.** A new test must fail before the fix; for a snapshot,
  break the code briefly and watch the diff appear.
- **Theme colours.** `test/styles.test.ts` fails on any colour in
  `styles.css` that is not an Obsidian theme variable (`var(--…)`), so the
  panel follows light, dark and community themes. Look at both themes too
  (below): a variable can still be the wrong one.
- Scripts (`scripts/*.ts`: version, release, phone) are tested the same way;
  their pure parts live apart from the parts that run `git`, `gh` or `docker`.

## E2E in real Obsidian (`npm run e2e`)

- **Framework.** [wdio-obsidian-service](https://webdriver.io/docs/wdio-obsidian-service)
  (API: https://jesse-r-s-hines.github.io/wdio-obsidian-service/) on
  WebdriverIO **9** with Mocha. The service downloads Obsidian into
  `.obsidian-cache/`, copies `e2e/vault/` to a throwaway vault, installs this
  folder as the plug-in (`plugins: ["."]`, so `main.js` must be built; the
  script does it), and launches it. Its template is
  https://github.com/jesse-r-s-hines/wdio-obsidian-service-sample-plugin.
- **Config:** `wdio.conf.mts`. Every spec runs twice: desktop, and the phone
  layout (`emulateMobile: true`, 390×844). `OBSIDIAN_VERSIONS` picks versions
  (default `OBSIDIAN_VERSIONS=latest/latest`).
- **Display:** `scripts/e2e.sh` starts Xvfb when there is no `DISPLAY`. Where
  Xvfb is not installed, the script unpacks Ubuntu's package into
  `.e2e-cache/` with `apt-get download`, which needs no sudo.
- **Bridge:** the stub bridge (`tests/unit/web/stub/server.mjs`), started as a
  child process in `onPrepare` on port 8766 with `--vault-root /stub/vault`. It
  is the same stub the web page's smoke tests use; keep it faithful to the real
  bridge, or tests pass on behaviour the bridge never has. It keeps a turn
  history in memory (`stub/history.mjs`: the `/api/sessions` routes, and
  `session.new` starting a session), shared by every socket so a reopened
  panel reads its conversation back.
- **Specs:** `e2e/specs/*.e2e.ts`. Useful calls:
  - `browser.executeObsidianCommand("onprem-jarvis-voice:<command id>")`
  - `browser.executeObsidian(({ app, obsidian }, arg) => …, arg)`: runs inside
    Obsidian. Captured variables do not cross; pass them as arguments.
  - `sendText(text)` in the spec sends a turn through the open panel's client.
  - `view.client.controller.dispatch(action)` puts the core in a state the
    stub cannot cause (a stalled recording); the spec for the audio restart
    does this.
  - A `SuggestModal` (the skill picker) lists `.suggestion-item`s; click one
    with `browser.execute`.
  - Plug-in settings: `app.plugins.plugins["onprem-jarvis-voice"]` (not in Obsidian's
    public types; cast it).
- **What to assert:** user-visible outcomes in the DOM (`.jarvis-status`,
  `.jarvis-main`, `.jarvis-chip`, `.jarvis-entry-text`, `.jarvis-entry-file`,
  `.jarvis-card`, `.jarvis-header`, `.jarvis-past-item`, `.jarvis-past-reading`;
  `click(selector)` in the spec clicks whether or not the phone's drawer shows
  it). Layout rules the phone needs (the text box in the top half,
  clear of the keyboard) are measured with `getBoundingClientRect`.

### E2E gotchas, learned the hard way

- **A spec runs twice, and the two hosts do not behave the same.** The
  composer's Enter key sends on a computer and adds a line on a phone
  (`web/core/composer.js`), so a test that presses Enter and expects a
  message passes on the desktop run and fails under `emulateMobile`. Read
  `Platform.isMobile` and branch, as the open-note test does for focus.
- **Assert the rule, not the browser's default.** The same test first checked
  that Return left a trailing newline in the box, which is Chrome's
  behaviour and not the plug-in's; what the plug-in decides is only that
  Return must not *send*.

- WebdriverIO 10 is out, but `wdio-obsidian-service` 3.x needs 9; keep `@wdio/*`
  on 9.x.
- wdio loads the config with jiti and runs workers under tsx (`NODE_OPTIONS`).
  The stub must be a child process with `NODE_OPTIONS` cleared, or its imports
  break; importing it into the config fails on its top-level `await`.
- In the phone layout the panel is a drawer. Opening a note closes it, so check
  text with `toHaveElementProperty("textContent", …)`, not `toHaveText` (which
  sees only what is on screen). Re-opening the drawer after a note was opened
  leaves emulateMobile's screen blank; send turns with `sendText` (or
  `submitText`, for the form's own handling) rather than typing after that.
  The panel then measures 0×0 although Obsidian reports the drawer open, so
  nothing in it can take focus: the focus check runs on desktop only, and the
  phone check covers it on the iPhone.
- **Desktop and phone layouts run one after the other** (`maxInstances: 1`):
  they share the stub's history, and one run's new session would move the
  other's turns. Each run starts a session of its own in `before`.
- Obsidian's `ButtonComponent.setWarning()` adds `mod-destructive` (with
  `mod-cta`), not `mod-warning`; find a modal's buttons by what is there.
- The past-sessions list formats times in the local zone and locale, so
  `npm test` runs with `TZ=UTC LANG=en_US.UTF-8`.
- `earliest` (the manifest's `minAppVersion`) resolves to a build that needs an
  Obsidian Insider account (`OBSIDIAN_EMAIL`, `OBSIDIAN_PASSWORD`), so only the
  latest release is tested.
- To see the screen, `await browser.saveScreenshot(path)` in a spec and open
  the PNG; measurements pass on layouts a person would call broken. The
  desktop run's screenshot is the reliable one; emulateMobile's is often blank.
  For the phone layout, set the panel up through its view (`quoteSelection`,
  `setOpenNote`) without opening a note, and it draws. For themes,
  `app.changeTheme("obsidian")` is dark and `"moonstone"` light.
- A layout rule from a phone bug becomes a measurement in a spec: the text box
  in the top half of the screen, every message inside the panel. Make it fail
  on the old CSS before trusting it.
- iOS cannot be driven at all (the service supports Android only, and a
  headless Linux host without `/dev/kvm` cannot run an emulator either).

`npm run e2e` runs headless, including on this project's ARM dev host:
`scripts/e2e.sh` starts Xvfb itself, and unpacks Ubuntu's `xvfb` package into
`.e2e-cache/` with `apt-get download` if the host has none, which needs no
`sudo`. Obsidian's own arm64 build downloads into `.obsidian-cache/`. There is
no need to move to a desktop to run it; **2026-11-12: verified on the Pi,
Obsidian 1.15.1, both layouts, about 90 s.**

## The phone check (`npm run phone`)

- `scripts/phone.ts` lists the phone-only steps, each with the bridge log
  event that proves it (`proof`), optional conditions (`holds`, worded by
  `needs`), and an event that disproves it (`disproof`). `npm run phone --
  --steps` prints the steps for the user; `npm run phone -- --since 30m` reads
  `docker logs bridge-bridge-1` (`JARVIS_BRIDGE_CONTAINER` overrides) and reports each as ✓ or ✗, with the phone's
  own warnings. It exits 1 if any step is unproved.
- **Run it before rebuilding the bridge.** `docker compose up --build`
  recreates the container, and that wipes the log the check reads.
- Proof comes from `bridge.client.*` events, which the client sends as
  `client.log`. A field must be on **both** lists: the browser's
  `SHIPPED_FIELDS` (`web/core/diagnostics.js`) and the bridge's
  `ALLOWED_FIELDS` (`src/onprem_jarvis/bridge/client_log.py`). A pytest fails if they
  differ.
- The phone check's own tests use made-up log lines, so they cannot catch a
  field the client never sends. After adding a step, prove it once against a
  real log (`npm run e2e` drives the stub, not the bridge; use the phone or a
  local bridge).
- Add a step only for what `npm test` and `npm run e2e` cannot reach, **and
  only if its proof is unique to it**. The iOS share sheet was step 9 until
  2026-11-16: its proof, `bridge.attachment.stored`, is written by any
  attachment, so the photo step passed it and the report claimed a route
  nobody had run (`docs/plans/parked/plan-ios-share-sheet-check.md`).

## Releasing

`npm run release` (commit first). It does nothing if neither
`clients/obsidian`, `web/core` nor `web/past_view.js` changed since the last release
(`-- --force` overrides). Otherwise it runs `check.sh` and `npm run e2e`,
picks the next `x.y.z` past the newest release tag or the manifest
(`scripts/version.ts`; set `version` in `manifest.json` by hand for a minor or
major bump), commits and pushes the bump, and creates a GitHub pre-release
with `main.js`, `manifest.json` and `styles.css`. BRAT on the phone, with
"Auto-update plugins at startup" on, installs it the next time Obsidian opens.
Commits need an identity; on a host with none configured, run it with `GIT_AUTHOR_NAME`,
`GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` set.

## A change, end to end

1. Write the failing test at the lowest layer that can see the behaviour:
   `panel.test.ts` for what the panel shows, an e2e spec for wiring, layout or
   Obsidian APIs, a phone step only for iOS.
2. Make it pass; `npm test`, `npm run check`, `npm run e2e`.
3. Commit; push (the hook runs `check.sh`).
4. `npm run release`.
5. Send the user `npm run phone -- --steps` if the slice touches audio, the
   mic or backgrounding; afterwards, `npm run phone -- --since <window>`.
