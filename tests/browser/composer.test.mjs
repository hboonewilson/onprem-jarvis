// The text box in a real browser (docs/plans/completed/plan-composer-multiline.md).
//
// The box was an `<input type="text">` until 2026-11-12, which cannot hold a
// newline at all. Three things only a browser can show: that the element
// really grows, that the Content-Security-Policy does not refuse the height
// written through the CSSOM, and that a typed newline survives all the way to
// the bridge. The last one is why the assertion is on the stub's echo of the
// text rather than on the transcript, which the page writes from its own
// optimistic state and would show a newline the wire had dropped.

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { browserUnavailable, openPage } from "./harness.mjs";

const BOX = '[data-role="text"]';
const USER_ENTRY = ".entry-user .entry-text";
const AGENT_ENTRY = ".entry-agent .entry-text";

/** The box's layout height, and whether it has more text than it can show. */
const boxSize = (page) =>
  page.$eval(BOX, (box) => ({
    height: Math.round(box.getBoundingClientRect().height),
    scrolls: box.scrollHeight > box.clientHeight,
    overflowY: box.style.overflowY,
  }));

describe("the composer is a real text box", async () => {
  const skip = await browserUnavailable();

  it("starts one row tall, with nothing refused by the CSP", { skip }, async () => {
    const rig = await openPage();
    try {
      const tag = await rig.page.$eval(BOX, (box) => box.tagName);
      const { height, scrolls } = await boxSize(rig.page);

      assert.equal(tag, "TEXTAREA", "an <input> cannot hold a newline");
      assert.equal(height, 44, "one row, as the stylesheet sets before any script runs");
      assert.equal(scrolls, false);
      assert.deepEqual(rig.violations, [], "the height is set through the CSSOM, which the CSP allows");
      assert.deepEqual(rig.errors, []);
    } finally {
      await rig.close();
    }
  });

  it("grows for a second line and sends it with its newline intact", { skip }, async () => {
    const rig = await openPage();
    try {
      await rig.page.click(BOX);
      const before = await boxSize(rig.page);

      await rig.page.keyboard.type("first");
      await rig.page.keyboard.press("Shift+Enter");
      await rig.page.keyboard.type("second");
      const grown = await boxSize(rig.page);

      assert.ok(grown.height > before.height, `the box stayed ${grown.height}px for two lines`);
      assert.equal(await rig.page.$eval(BOX, (box) => box.value), "first\nsecond");

      await rig.page.keyboard.press("Enter");

      // The stub answers "You said: <text>.", so this is the text the bridge
      // received, not the text the page drew for itself.
      await rig.page.waitForSelector(AGENT_ENTRY);
      const heard = await rig.page.textContent(AGENT_ENTRY);
      assert.match(heard, /^You said: first\nsecond\./);
      assert.equal(await rig.page.textContent(USER_ENTRY), "first\nsecond");
      assert.deepEqual(rig.violations, []);
    } finally {
      await rig.close();
    }
  });

  it("is back to one row once the message has gone", { skip }, async () => {
    const rig = await openPage();
    try {
      await rig.page.click(BOX);
      const before = await boxSize(rig.page);
      await rig.page.keyboard.type("one");
      await rig.page.keyboard.press("Shift+Enter");
      await rig.page.keyboard.type("two");
      const grown = await boxSize(rig.page);
      assert.ok(grown.height > before.height, "nothing to shrink back from");

      await rig.page.keyboard.press("Enter");
      await rig.page.waitForSelector(USER_ENTRY);

      assert.equal(await rig.page.$eval(BOX, (box) => box.value), "");
      assert.deepEqual(await boxSize(rig.page), before);
    } finally {
      await rig.close();
    }
  });

  it("stops growing at its limit and scrolls instead", { skip }, async () => {
    const rig = await openPage();
    try {
      await rig.page.click(BOX);
      for (let line = 0; line < 20; line++) {
        if (line > 0) await rig.page.keyboard.press("Shift+Enter");
        await rig.page.keyboard.type(`line ${line}`);
      }
      const full = await boxSize(rig.page);

      // Eight rows of 20px, plus 22px of padding and 2px of border.
      assert.equal(full.height, 184, "MAX_COMPOSER_ROWS of text, and no more");
      assert.equal(full.scrolls, true, "the rest of the text must still be reachable");
      assert.equal(full.overflowY, "auto");
      assert.deepEqual(rig.violations, []);
      assert.deepEqual(rig.errors, []);
    } finally {
      await rig.close();
    }
  });
});
