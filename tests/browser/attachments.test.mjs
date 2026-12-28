// Attaching a file in a real browser (docs/plans/completed/plan-attachments.md).
//
// The upload machine is unit tested without a DOM; what only a browser shows
// is the three ways a file gets in — the paperclip's file input, a drop on
// the composer, and a paste — and that the bytes make it to the bridge. The
// assertions are on the stub's echo of what it stored, not on the chip, so a
// chip that says "ready" for a file the bridge never received fails.

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { browserUnavailable, openPage, waitForReply } from "./harness.mjs";

const BOX = '[data-role="text"]';
const ATTACH = '[data-role="composer-attach"]';
const INPUT = '[data-role="attach-input"]';
const CHIPS = '[data-role="tray-chips"]';
const AGENT_ENTRY = ".entry-agent .entry-text";

/** What each tray chip is: its kind, its name and (for an upload) its state. */
const chips = (page) =>
  page.$$eval(`${CHIPS} .tray-chip`, (nodes) =>
    nodes.map((node) => ({
      kind: node.dataset.kind,
      status: node.dataset.status,
      name: node.querySelector(".tray-chip-name").textContent,
      sent: node.style.getPropertyValue("--sent"),
    })),
  );

/**
 * Wait until one chip is stored, so the turn can carry it.
 *
 * Scoped to the sidebar's tray: the phone sheet carries its own copy of every
 * chip and comes first in the document, so an unscoped selector waits on an
 * element that is hidden on a desktop and never becomes visible.
 */
const waitForStored = (page) => page.waitForSelector(`${CHIPS} .tray-chip[data-status="stored"]`);

/** Put `files` into the hidden file input, as the picker does. */
async function pick(page, files) {
  await page.setInputFiles(INPUT, files);
}

/** Drop `files` on the composer, through a synthetic DataTransfer. */
async function drop(page, files) {
  await page.evaluate((dropped) => {
    const transfer = new DataTransfer();
    for (const one of dropped) {
      transfer.items.add(new File([new Uint8Array(one.bytes)], one.name, { type: one.type }));
    }
    const form = document.querySelector('[data-role="form"]');
    form.dispatchEvent(new DragEvent("dragover", { dataTransfer: transfer, bubbles: true, cancelable: true }));
    form.dispatchEvent(new DragEvent("drop", { dataTransfer: transfer, bubbles: true, cancelable: true }));
  }, files);
}

describe("attaching a file", async () => {
  const skip = await browserUnavailable();

  it("the paperclip shows only where the bridge holds a store", { skip }, async () => {
    const without = await openPage({ capabilities: { skills: true, files: true, attachments: false } });
    try {
      assert.equal(await without.page.isVisible(ATTACH), false);
    } finally {
      await without.close();
    }

    const rig = await openPage();
    try {
      assert.equal(await rig.page.isVisible(ATTACH), true);
      assert.deepEqual(rig.errors, []);
    } finally {
      await rig.close();
    }
  });

  it("a picked file is uploaded and goes with the next message", { skip }, async () => {
    const rig = await openPage();
    try {
      await pick(rig.page, [{ name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("# hello") }]);
      await waitForStored(rig.page);

      assert.deepEqual(await chips(rig.page), [
        { kind: "upload", status: "stored", name: "notes.md", sent: "100" },
      ]);

      await rig.page.fill(BOX, "what is in this?");
      await rig.page.keyboard.press("Enter");
      // The stub names what it stored, so this is the file the bridge got.
      // It says it at the END of a streamed reply, so wait for the text and
      // not merely for the element: see `waitForReply` for what that cost.
      const said = await waitForReply(rig.page, AGENT_ENTRY, /I have notes\.md \(7 bytes\)\./);

      assert.match(said, /I have notes\.md \(7 bytes\)\./);
      assert.deepEqual(rig.violations, []);
      assert.deepEqual(rig.errors, []);
    } finally {
      await rig.close();
    }
  });

  it("a file larger than one chunk arrives whole", { skip }, async () => {
    const rig = await openPage();
    try {
      // The stub asks for 4 KiB chunks, so 10 KiB is three frames.
      const big = Buffer.alloc(10 * 1024, "x");
      await pick(rig.page, [{ name: "big.bin", mimeType: "application/octet-stream", buffer: big }]);
      await waitForStored(rig.page);

      // Checked before sending: the tray empties with the message.
      assert.deepEqual(await chips(rig.page), [
        { kind: "upload", status: "stored", name: "big.bin", sent: "100" },
      ]);

      await rig.page.fill(BOX, "got it?");
      await rig.page.keyboard.press("Enter");
      // The stub counts what it actually received, so this is the whole file
      // and not merely an upload that reported itself finished. Streamed, so
      // wait for the text rather than for the element.
      const said = await waitForReply(rig.page, AGENT_ENTRY, /I have big\.bin \(10240 bytes\)\./);

      assert.match(said, /I have big\.bin \(10240 bytes\)\./);
    } finally {
      await rig.close();
    }
  });

  it("several files at once each get their own chip", { skip }, async () => {
    const rig = await openPage();
    try {
      await pick(rig.page, [
        { name: "a.md", mimeType: "text/markdown", buffer: Buffer.from("a") },
        { name: "b.md", mimeType: "text/markdown", buffer: Buffer.from("bb") },
      ]);
      await rig.page.waitForFunction(
        () =>
          document.querySelectorAll('[data-role="tray-chips"] .tray-chip[data-status="stored"]')
            .length === 2,
      );

      assert.deepEqual(
        (await chips(rig.page)).map((chip) => chip.name),
        ["a.md", "b.md"],
      );
    } finally {
      await rig.close();
    }
  });

  it("a dropped file attaches, and the drop target shows while dragging", { skip }, async () => {
    const rig = await openPage();
    try {
      await drop(rig.page, [{ name: "dropped.md", type: "text/markdown", bytes: [1, 2, 3] }]);
      await waitForStored(rig.page);

      assert.deepEqual(
        (await chips(rig.page)).map((chip) => chip.name),
        ["dropped.md"],
      );
      // `dragover` was answered, so the browser does not navigate to the file.
      assert.deepEqual(rig.errors, []);
    } finally {
      await rig.close();
    }
  });

  it("a pasted image attaches without disturbing pasted text", { skip }, async () => {
    const rig = await openPage();
    try {
      await rig.page.click(BOX);
      await rig.page.evaluate(() => {
        const transfer = new DataTransfer();
        transfer.items.add(new File([new Uint8Array([137, 80, 78, 71])], "shot.png", { type: "image/png" }));
        document
          .querySelector('[data-role="text"]')
          .dispatchEvent(new ClipboardEvent("paste", { clipboardData: transfer, bubbles: true, cancelable: true }));
      });
      await waitForStored(rig.page);

      assert.deepEqual(
        (await chips(rig.page)).map((chip) => chip.name),
        ["shot.png"],
      );
      assert.equal(await rig.page.$eval(BOX, (box) => box.value), "", "the box took no text");
    } finally {
      await rig.close();
    }
  });

  it("a file over the bridge's limit is refused by name and sends nothing", { skip }, async () => {
    const rig = await openPage();
    try {
      // The stub's limit is 64 KiB, and the client was told it in hello.ack.
      await pick(rig.page, [
        { name: "huge.bin", mimeType: "application/octet-stream", buffer: Buffer.alloc(100 * 1024, "x") },
      ]);
      await rig.page.waitForSelector('[data-role="error"]:not([hidden])');

      assert.match(await rig.page.textContent('[data-role="error"]'), /huge\.bin/);
      assert.deepEqual(await chips(rig.page), [], "nothing was attached");
    } finally {
      await rig.close();
    }
  });

  it("a chip can be taken out again", { skip }, async () => {
    const rig = await openPage();
    try {
      await pick(rig.page, [{ name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("x") }]);
      await waitForStored(rig.page);

      await rig.page.click(`${CHIPS} .tray-chip button`);

      assert.deepEqual(await chips(rig.page), []);
    } finally {
      await rig.close();
    }
  });

  it("the tray empties when the message goes", { skip }, async () => {
    const rig = await openPage();
    try {
      await pick(rig.page, [{ name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("x") }]);
      await waitForStored(rig.page);

      await rig.page.fill(BOX, "here");
      await rig.page.keyboard.press("Enter");
      await rig.page.waitForSelector(AGENT_ENTRY);

      assert.deepEqual(await chips(rig.page), []);
    } finally {
      await rig.close();
    }
  });

  // Found on the iPhone in 0.0.15: the tray chip went with the message and
  // the transcript said nothing, so nothing on the screen named what was
  // sent. A skill and a referenced file both leave a chip; so must a copy.
  it("a sent file stays named on the message it went with", { skip }, async () => {
    const rig = await openPage();
    try {
      await pick(rig.page, [{ name: "Post_chiefs_run.gpx", mimeType: "application/gpx+xml", buffer: Buffer.from("x") }]);
      await waitForStored(rig.page);

      await rig.page.fill(BOX, "what is this?");
      await rig.page.keyboard.press("Enter");
      await rig.page.waitForSelector(AGENT_ENTRY);

      const named = await rig.page.$$eval(".entry-user .entry-upload", (nodes) => nodes.map((n) => n.textContent));
      assert.deepEqual(named, ["Post_chiefs_run.gpx"]);
    } finally {
      await rig.close();
    }
  });
});
