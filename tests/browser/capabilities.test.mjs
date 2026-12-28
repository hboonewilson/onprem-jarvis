// The Skills and Files affordances appear and disappear in a real browser
// according to what the backend declares in `hello.ack`
// (docs/plans/completed/plan-open-source.md, slice 4). The pure view model is
// unit tested; what is checked here is that `context.css` actually hides
// things, including against the phone sheet's own rules.

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { browserUnavailable, openPage } from "./harness.mjs";

const TAB_SKILLS = '[data-role="tab-skills"]';
const TAB_FILES = '[data-role="tab-files"]';

/** Whether each selector is visible on the page the stub serves for `capabilities`. */
async function visibility(capabilities, selectors, { phone = false } = {}) {
  const rig = await openPage({ capabilities });
  try {
    if (phone) await rig.page.setViewportSize({ width: 390, height: 844 });
    const seen = {};
    for (const [name, selector] of Object.entries(selectors)) {
      seen[name] = await rig.page.isVisible(selector);
    }
    assert.deepEqual(rig.errors, [], "no console errors while deciding what to show");
    return seen;
  } finally {
    await rig.close();
  }
}

describe("context affordances follow the declared capabilities", async () => {
  const skip = await browserUnavailable();

  it("a backend declaring both shows both tabs", { skip }, async () => {
    const seen = await visibility({ skills: true, files: true }, { skills: TAB_SKILLS, files: TAB_FILES });

    assert.deepEqual(seen, { skills: true, files: true });
  });

  it("a backend with skills and no files hides the Files tab", { skip }, async () => {
    const seen = await visibility({ skills: true, files: false }, { skills: TAB_SKILLS, files: TAB_FILES });

    assert.deepEqual(seen, { skills: true, files: false });
  });

  it("a backend with files and no skills hides the Skills tab and filters files", { skip }, async () => {
    const rig = await openPage({ capabilities: { skills: false, files: true } });
    try {
      assert.equal(await rig.page.isVisible(TAB_SKILLS), false);
      assert.equal(await rig.page.isVisible(TAB_FILES), true);
      assert.equal(await rig.page.getAttribute('[data-role="app"]', "data-tab"), "files");
      assert.equal(await rig.page.getAttribute('[data-role="skills-filter"]', "placeholder"), "Filter files");
      assert.deepEqual(rig.errors, []);
    } finally {
      await rig.close();
    }
  });

  it("a backend declaring neither hides the sidebar, its openers and the tray", { skip }, async () => {
    const seen = await visibility(
      { skills: false, files: false },
      {
        sidebar: '[data-role="sidebar"]',
        toggle: '[data-role="sidebar-toggle"]',
        tray: '[data-role="tray"]',
        transcriptToggle: '[data-role="transcript-toggle"]',
      },
    );

    assert.deepEqual(seen, { sidebar: false, toggle: false, tray: false, transcriptToggle: true });
  });

  it("a backend declaring neither hides the phone's context openers too", { skip }, async () => {
    // The phone sheet re-declares `.side { display: flex }`, so this is the
    // case that the capability rules have to outrank (`context.css`, last block).
    const seen = await visibility(
      { skills: false, files: false },
      {
        sidebar: '[data-role="sidebar"]',
        sheetButton: '[data-role="sidebar-btn"]',
        composerButton: '[data-role="composer-skills"]',
        transcriptSheet: '[data-role="sheet"]',
      },
      { phone: true },
    );

    assert.deepEqual(seen, {
      sidebar: false,
      sheetButton: false,
      composerButton: false,
      transcriptSheet: true,
    });
  });

  it("a backend declaring neither is never asked for skills or files", { skip }, async () => {
    const rig = await openPage({ capabilities: { skills: false, files: false } });
    try {
      // The stub refuses what it did not declare, so an error line here would
      // mean the page asked anyway.
      await rig.page.waitForSelector('[data-role="connection"][data-tone="ok"]', { timeout: 10_000 });
      assert.deepEqual(rig.errors, []);
      assert.equal(await rig.page.isVisible('[data-role="error"]'), false);
    } finally {
      await rig.close();
    }
  });
});
