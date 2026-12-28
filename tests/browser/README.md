# tests/browser — the page in a real browser

The unit suite (`node --test 'tests/unit/web/**/*.test.mjs'`) covers everything
the page decides without a browser. Three things it cannot see:

- **A Content-Security-Policy refusal.** The bridge sends a CSP that forbids
  inline script and inline style (`CSP` in `src/onprem_jarvis/bridge/server.py`). A
  violation is silent: the element simply does not get its style, and the only
  trace is a console error. That is why `web/boot.js` exists and why the
  waveform bars carry `data-h`/`data-d` instead of `style="--h: …"`.
- **CSS actually hiding something.** Slice 4's capability rules sit near the
  end of `web/context.css` and have to outrank the phone sheet's own
  `.side { display: flex }` above them. Only a browser resolves that.
- **A console error on load** from any cause at all.

So these tests drive the real page, served by the stub bridge under the real
CSP, in a real Chromium.

## Run them

```bash
cd tests/browser && npm install && npx playwright install chromium   # once
node --test 'tests/browser/**/*.test.mjs'                            # from the repo root
```

Both steps are **optional**: without Playwright, or without its browser
binaries, every test in this folder skips with the reason rather than failing
(`browserUnavailable` in `harness.mjs`). Nothing else in the repo depends on
them, and `web/` itself still has no npm dependency and must keep none
(`ARCHITECTURE.md` §5) — Playwright is a dev dependency of this folder only,
declared in `tests/browser/package.json` and pinned to an exact version.

## What it costs

| | |
| --- | --- |
| `playwright` + `playwright-core` | about 19 MB in `tests/browser/node_modules/` |
| Chromium + headless shell + ffmpeg | about 680 MB in `~/.cache/ms-playwright/`, per Playwright version |
| Runtime | about 11 s for the whole folder on a Raspberry Pi 5 |

Verified on linux/arm64 (Raspberry Pi, 2026-11-04): Playwright publishes
arm64 Chromium builds, they download and launch, and the suite is green.

## Files

| File | Concern |
| --- | --- |
| `harness.mjs` | `browserUnavailable()` (why to skip) and `openPage({capabilities})`: the stub bridge on an ephemeral port, a Chromium page loaded against it, and every console line, uncaught error and CSP report collected |
| `page.test.mjs` | The page loads clean under the real CSP, no inline script or style is left in the served markup, and every waveform bar is shaped through the CSSOM down to its layout height |
| `composer.test.mjs` | The text box: it is a textarea, it grows for a second line and stops at eight rows, a typed newline reaches the bridge (asserted on the stub's echo, not the page's own transcript), and the height it writes through the CSSOM is not refused |
| `attachments.test.mjs` | The three ways a file gets in (the paperclip's input, a drop, a paste), a multi-chunk upload arriving whole, a file over the bridge's limit refused by name, and the chip's own buttons. The assertions read the stub's echo of what it stored, so a chip saying "ready" for a file the bridge never got fails |
| `capabilities.test.mjs` | The Skills and Files tabs, the sidebar, its two phone openers and the tray appear and disappear with what the backend declares in `hello.ack` |

## Still needs a human

Hardware the browser cannot fake: real microphone capture, real speaker
output, and iOS Safari's own rules. `web/README.md` holds that exit test.

## The microphone

`microphone.test.mjs` runs the capture path against Chromium's fake device
(`--use-fake-device-for-media-stream`), with the permission granted up front
by the harness. The page's own `getUserMedia`, `MediaRecorder` and level
metering all run for real; only the hardware is fake.

It asserts the page reaches `thinking`, because that state is only reached
after the recorder produced bytes, the audio frames passed the protocol codec
and the bridge answered. **Playback is not asserted**: headless Chromium has
no audio output device, and a speaker and an ear are the one part of a voice
turn no test stands in for.

A second test takes the permission away and insists the page does not sit in
`listening` with no microphone — the state a reader reads as "the button does
nothing", which `README.md`'s troubleshooting table promises a symptom for.
