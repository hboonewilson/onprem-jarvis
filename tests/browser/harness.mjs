// Shared rig for the browser-level tests: the stub bridge serving the real
// page under the real Content-Security-Policy, and a real Chromium looking at
// it, with everything the console said collected.
//
// Playwright is a dev-only dependency of this folder (`tests/browser/package.json`).
// `web/` itself still has none and must keep none: ARCHITECTURE.md section 5.

import { readFile } from "node:fs/promises";

import { DEFAULT_TTS, startStub } from "../unit/web/stub/server.mjs";

/** Why Playwright could not run, or false when it can. Checked once per process. */
let unavailable = false;
let chromium = null;

/**
 * Load Playwright and its browser, or say why not.
 *
 * The browser binaries are a separate ~680 MB download per version
 * (`npx playwright install chromium`), so a clone that has not run it, or a
 * platform with no build, must skip these tests rather than fail them.
 *
 * @returns {Promise<string|false>} The reason to skip, or false when ready.
 */
export async function browserUnavailable() {
  if (chromium !== null || unavailable !== false) return unavailable;
  try {
    ({ chromium } = await import("playwright"));
  } catch (error) {
    unavailable = `Playwright is not installed: ${error.message}. Run 'npm install' in tests/browser/.`;
    return unavailable;
  }
  try {
    const browser = await chromium.launch();
    await browser.close();
  } catch (error) {
    chromium = null;
    unavailable = `Chromium will not launch: ${error.message}. Run 'npx playwright install chromium' in tests/browser/.`;
  }
  return unavailable;
}

/**
 * The page, loaded and connected, against a stub bridge declaring `capabilities`.
 *
 * @param {{capabilities?: {skills: boolean, files: boolean}, microphone?: boolean}} options
 *   capabilities: what the stub's backend declares in `hello.ack`; both by default.
 *   microphone: give the page a working fake microphone. Chromium then answers
 *   `getUserMedia` with a generated tone instead of prompting, and the
 *   permission is granted up front, so the capture path runs unattended. The
 *   whole microphone leg used to be testable only by a person pressing the
 *   button on a real device.
 * @returns {Promise<object>} `{page, console, errors, violations, close()}`:
 *   `console` is every console line as `{type, text}`, `errors` the error ones
 *   plus uncaught exceptions, `violations` the CSP reports the page itself saw.
 */
export async function openPage({ capabilities, microphone = false } = {}) {
  const ttsBytes = new Uint8Array(await readFile(DEFAULT_TTS));
  const server = await startStub({ port: 0, ttsBytes, stepMs: 5, capabilities });
  // A fake capture device, not a fake permission dialog: the page's own
  // getUserMedia, MediaRecorder and level metering all run for real against it.
  const browser = await chromium.launch({
    args: microphone
      ? ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
      : [],
  });
  const origin = `http://127.0.0.1:${server.address().port}`;
  const context = await browser.newContext();
  if (microphone) await context.grantPermissions(["microphone"], { origin });
  const page = await context.newPage();

  const lines = [];
  const errors = [];
  const violations = [];
  page.on("console", (message) => {
    lines.push({ type: message.type(), text: message.text() });
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(`${error.name}: ${error.message}`));
  // A CSP refusal is reported to the document as well as logged, and the event
  // names the directive, which a console string only describes in prose.
  await page.exposeFunction("reportViolation", (report) => void violations.push(report));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      window.reportViolation({ directive: event.effectiveDirective, blocked: event.blockedURI });
    });
  });

  await page.goto(`${origin}/`, { waitUntil: "load" });
  // The page draws nothing until the bridge's hello.ack lands.
  await page.waitForSelector('[data-role="app"][data-context]');

  return {
    page,
    console: lines,
    errors,
    violations,
    async close() {
      await browser.close();
      await new Promise((done) => server.close(done));
    },
  };
}

/**
 * Wait for a streamed agent reply to finish arriving, then return its text.
 *
 * `page.waitForSelector(".entry-agent .entry-text")` is not enough, and the
 * difference is invisible until it is not. The reply is streamed: the element
 * appears when the first chunk lands and fills in afterwards, so reading
 * `textContent` straight after the selector resolves reads a half-written
 * reply. Two tests in `attachments.test.mjs` asserted on text the stub only
 * says at the very end, and CI had been failing on them since at least
 * 2026-12-05 with
 *
 *     Input: 'You said: what is in this?. This is the stub bridge. I have '
 *
 * cut off exactly where the next chunk would have continued. Nothing local
 * caught it: `scripts/check.sh` runs `tests/unit/web/`, never this folder,
 * because of that ~680 MB Chromium, and this suite skips itself when
 * Playwright is absent. CI was the only place it ran, and nobody read it.
 *
 * @param {import("playwright").Page} page The rig's page.
 * @param {string} selector The element the reply is written into.
 * @param {string|RegExp} want Text the finished reply must contain or match.
 * @returns {Promise<string>} The element's text once `want` is in it.
 */
export async function waitForReply(page, selector, want) {
  const source = want instanceof RegExp ? want.source : null;
  const flags = want instanceof RegExp ? want.flags : null;
  await page.waitForFunction(
    ([sel, literal, pattern, patternFlags]) => {
      const text = document.querySelector(sel)?.textContent ?? "";
      return pattern === null ? text.includes(literal) : new RegExp(pattern, patternFlags).test(text);
    },
    [selector, source === null ? want : null, source, flags],
  );
  return page.textContent(selector);
}
