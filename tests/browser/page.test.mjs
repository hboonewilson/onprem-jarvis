// The page in a real browser: it must load clean under the bridge's real
// Content-Security-Policy, and the waveform must still be shaped now that the
// bars carry `data-h`/`data-d` and `boot.js` applies them through the CSSOM.
//
// A CSP refusal is silent except in the console, which is exactly the failure
// the unit suite cannot see.

import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";

import { browserUnavailable, openPage } from "./harness.mjs";

describe("the page in a browser", async () => {
  const skip = await browserUnavailable();
  let rig;

  before(async () => {
    if (!skip) rig = await openPage();
  });

  after(async () => {
    if (rig) await rig.close();
  });

  it("loads with nothing refused by the Content-Security-Policy", { skip }, () => {
    assert.deepEqual(rig.violations, []);
  });

  it("loads with no console errors at all", { skip }, () => {
    assert.deepEqual(rig.errors, []);
  });

  it("serves the policy that forbids inline script and style", { skip }, async () => {
    const response = await rig.page.request.get(rig.page.url());
    const policy = response.headers()["content-security-policy"];

    assert.match(policy, /default-src 'self'/);
    assert.ok(!policy.includes("unsafe-inline"), policy);
  });

  it("has no inline script or style in the markup the bridge serves", { skip }, async () => {
    // The served HTML, not the live DOM: `boot.js` legitimately writes
    // `element.style` through the CSSOM, which the policy allows, and that
    // leaves a `style` attribute behind on every bar.
    const html = await (await rig.page.request.get(rig.page.url())).text();

    assert.ok(!/<script(?![^>]*\bsrc=)/i.test(html), "a <script> with no src would be refused");
    assert.ok(!/\sstyle=/i.test(html), "a style attribute in the markup would be refused");
  });

  it("shapes every waveform bar through the CSSOM", { skip }, async () => {
    const bars = await rig.page.evaluate(() =>
      [...document.querySelectorAll(".bar")].map((bar) => ({
        h: getComputedStyle(bar).getPropertyValue("--h").trim(),
        d: getComputedStyle(bar).getPropertyValue("--d").trim(),
      })),
    );

    assert.equal(bars.length, 24, "the design's 24 bars");
    for (const bar of bars) {
      assert.match(bar.h, /^0\.\d+$/, `--h on every bar, got '${bar.h}'`);
      assert.match(bar.d, /^\d\.\d+s$/, `--d on every bar, got '${bar.d}'`);
    }
  });

  it("connects to the bridge and says it is ready", { skip }, async () => {
    await rig.page.waitForSelector('[data-role="connection"][data-tone="ok"]', { timeout: 10_000 });

    assert.equal(await rig.page.textContent('[data-role="connection-text"]'), "Connected");
    assert.equal(await rig.page.textContent('[data-role="label"]'), "Ready");
  });

  // Last, because it writes `data-mode` itself rather than waiting for a turn.
  it("gives bars of different declared heights different heights on screen", { skip }, async () => {
    // Proof `--h` reaches the layout and not just the style attribute: the
    // markup's first bar is 0.42 and its second 0.84, and `styles.css` turns
    // `--h` into a height only while the orb is live. `data-mode` is the
    // page's own contract with its CSS (`render` in views.js), so setting it
    // here exercises exactly the pair that CSP broke, with no audio needed.
    // The computed height, not the bounding box: the bars are also mid-animation
    // on a scaleY, each at its own `--d` offset, which a box would make flaky.
    const heights = await rig.page.evaluate(() => {
      document.querySelector('[data-role="app"]').dataset.mode = "speaking";
      return [...document.querySelectorAll(".bar")].slice(0, 2).map((bar) => parseFloat(getComputedStyle(bar).height));
    });

    assert.ok(heights[0] > 4, `the shape must reach the layout, got ${heights}`);
    assert.ok(heights[1] > heights[0], `expected the taller bar to be taller, got ${heights}`);
  });
});
