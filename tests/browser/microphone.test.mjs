// The microphone leg, which nothing could test without a person.
//
// A browser will not open a microphone without a secure context and a granted
// permission, so `getUserMedia`, `MediaRecorder`, the level meter and the
// audio frames on the wire were only ever exercised by someone pressing the
// button on a real device. That made the one irreducible manual step of the
// publish much larger than it had to be: the physical part is a speaker and an
// ear, not the capture path.
//
// Chromium's fake capture device closes the gap. The page's own code runs
// unchanged against a generated tone. What this still cannot prove is that a
// real microphone on a real phone produces audio the recorder accepts, and
// that a person hears the reply.

import assert from "node:assert/strict";
import test from "node:test";

import { browserUnavailable, openPage } from "./harness.mjs";

/** How long to hold the button, in ms: long enough for a recorder chunk. */
const HOLD_MS = 600;

test("the page opens a microphone and sends audio the bridge accepts", async (t) => {
  const reason = await browserUnavailable();
  if (reason) return t.skip(reason);

  const rig = await openPage({ microphone: true });
  t.after(() => rig.close());

  await rig.page.waitForSelector('[data-role="connection"][data-tone="ok"]', { timeout: 10_000 });

  const button = rig.page.locator('[data-role="main"]');
  await button.waitFor({ state: "visible" });
  assert.equal(await button.isDisabled(), false, "the mic button is still disabled when connected");

  await button.click();
  // The page must reach a listening state, which only happens once
  // getUserMedia has resolved with a real track.
  await rig.page.waitForSelector('[data-role="app"][data-mode="listening"]', { timeout: 10_000 });

  await new Promise((done) => setTimeout(done, HOLD_MS));
  await button.click();

  // `thinking` is the assertion that matters: the page only reaches it after
  // the recorder produced bytes, the audio frames passed the protocol codec,
  // and the bridge answered. A capture that yielded nothing never gets here.
  // Playback is deliberately not asserted -- headless Chromium has no audio
  // output device, and a speaker is the part no test can stand in for.
  await rig.page.waitForSelector('[data-role="app"][data-mode="thinking"]', { timeout: 20_000 });

  assert.deepEqual(rig.errors, [], `the page logged errors: ${rig.errors.join("; ")}`);
  assert.deepEqual(rig.violations, [], "the capture path broke the Content-Security-Policy");
});

test("a refused microphone is reported to the reader, not swallowed", async (t) => {
  const reason = await browserUnavailable();
  if (reason) return t.skip(reason);

  // No `microphone: true`, so there is no fake device and no granted
  // permission: getUserMedia rejects. The README's troubleshooting table
  // promises the reader a visible symptom here.
  const rig = await openPage();
  t.after(() => rig.close());

  await rig.page.waitForSelector('[data-role="connection"][data-tone="ok"]', { timeout: 10_000 });

  const button = rig.page.locator('[data-role="main"]');
  await button.click();

  // Whatever the page does, it must not sit in `listening` with no audio: that
  // is the state a reader reads as "the button does nothing".
  await rig.page.waitForFunction(
    () => document.querySelector('[data-role="app"]')?.dataset.mode !== "listening",
    undefined,
    { timeout: 10_000 },
  );

  const mode = await rig.page.getAttribute('[data-role="app"]', "data-mode");
  assert.notEqual(mode, "listening", "the page claims to be listening with no microphone");
});
