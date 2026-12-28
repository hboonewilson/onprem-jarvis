# Plan: test the Obsidian plug-in without the phone

Status: **done** (2026-10-22), merged (`b41083e`). The guide for agents is
`clients/obsidian/TESTING.md`. Parent: [[plan-obsidian-plugin]].

## Goal

Take the user out of the release loop: versions bump themselves, releases
arrive on their own, and everything that can be checked on the development
host is, so the
phone sees one short checklist per slice.

## What shipped

| Layer | What | Catches |
| --- | --- | --- |
| `scripts/check.sh` + pre-push hook; `npm run release` | Every suite; release checks, bumps, commits, pushes and publishes | Regressions before a push |
| `npm test` | The panel as a pure view-model (`src/panel.ts`), snapshot-tested over scripted runs of the real reducer | A missing button or wrong card, as a snapshot diff |
| `npm run e2e` | `wdio-obsidian-service`: real Obsidian on the development host under xvfb, desktop and `emulateMobile`, against the stub bridge | The plug-in loads, registers its view, commands and menus, and talks to a bridge |
| `npm run phone` | Five phone-only steps; the outcome read from the bridge log | iOS audio and mic rules, backgrounding |

Plus, on the phone once: BRAT › **Auto-update plugins at startup**.

## Decision log and gotchas

- **Releases stay local** (`gh` on the development host), not GitHub Actions:
  that host is already signed in. The patch bumps past the newest `x.y.z`
  tag or the manifest, whichever is newer. A release is skipped when neither
  `clients/obsidian` nor `web/core` changed.
- **Snapshots** use Node's built-in `t.assert.snapshot`, stored as plain text
  in `clients/obsidian/test/snapshots/` so a diff reads like the screen.
- **e2e:** Obsidian 1.14.4, ~25 s once cached (~800 MB in `.obsidian-cache/`).
  Xvfb comes from `apt-get download`, no sudo. The stub bridge runs with
  `NODE_OPTIONS` cleared, since wdio's tsx loader breaks its imports.
  WebdriverIO stays on 9.x. Only the latest Obsidian is tested ("earliest"
  needs an Insider account). The release runs e2e; the pre-push hook does not.
- **iOS is not emulated:** the service supports Android, not iOS, and the development host
  has no `/dev/kvm`.
- **The stub must match the bridge.** The first e2e run found the stub never
  sent `reply.segment`, so the reply card never appeared.
- **Run `npm run phone` before rebuilding the bridge.** A rebuild recreates
  the container and wipes its log, which lost one phone run.
- **Client-log fields must match on both sides.** The bridge allowlist gained
  `files`, but the browser's `SHIPPED_FIELDS` did not; a pytest now keeps the
  two lists equal.
- BRAT orders releases by semver; Obsidian reads plain `x.y.z` only.

## References

- `wdio-obsidian-service`: https://webdriver.io/docs/wdio-obsidian-service
- Obsidian Hub, "for Plugin Developers to Automate Tests":
  https://publish.obsidian.md/hub/04+-+Guides%2C+Workflows%2C+%26+Courses/for+Plugin+Developers+to+Automate+Tests
