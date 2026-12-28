// The plug-in in real Obsidian, against the stub bridge: it loads, its panel
// connects and runs a turn, and notes and selections reach the tray by
// command and menu.
import { browser, expect } from "@wdio/globals";
import { join } from "node:path";

import { Key } from "webdriverio";
import { before, describe, it } from "mocha";

import { STUB_URL } from "../stub.ts";

/** Send a text turn through the open panel's client, as its Send button does. */
async function sendText(text: string): Promise<void> {
  await browser.executeObsidian(({ app }, message) => {
    const view = app.workspace.getLeavesOfType("onprem-jarvis-voice")[0].view as unknown as {
      client: { controller: { sendText(text: string): void } };
    };
    view.client.controller.sendText(message);
  }, text);
}

/** The text of each message by `role` (".jarvis-user"), newest first, on screen or not. */
async function entryTexts(role: string): Promise<string[]> {
  return browser.execute((selector) => [...document.querySelectorAll(selector)].map((e) => e.textContent ?? ""), `${role} .jarvis-entry-text`);
}

/** What the open suggestion list offers, by its text. */
async function suggestions(): Promise<string[]> {
  return browser.execute(() => [...document.querySelectorAll(".suggestion-item")].map((e) => e.textContent ?? ""));
}

/** Submit the panel's text box as its Send button does, the drawer open or not. */
async function submitText(text: string): Promise<void> {
  await browser.execute((message) => {
    (document.querySelector(".jarvis-form textarea") as HTMLTextAreaElement).value = message;
    (document.querySelector(".jarvis-form") as HTMLFormElement).requestSubmit();
  }, text);
}

/** The titles of what a note's menu offers. */
async function fileMenuTitles(path: string): Promise<string[]> {
  return browser.executeObsidian(({ app, obsidian }, file) => {
    const menu = new obsidian.Menu();
    app.workspace.trigger("file-menu", menu, app.vault.getAbstractFileByPath(file), "file-explorer");
    // Menu items are not in Obsidian's public types.
    return (menu as unknown as { items: { titleEl: HTMLElement }[] }).items.map((item) => item.titleEl.textContent ?? "");
  }, path);
}

/** Click `selector` whether or not the phone layout's drawer shows it. */
async function click(selector: string): Promise<void> {
  await browser.$(selector).waitForExist();
  await browser.execute((s) => (document.querySelector(s) as HTMLElement).click(), selector);
}

describe("Jarvis panel", function () {
  before(async function () {
    await browser.executeObsidian(async ({ app }, url) => {
      // Obsidian's plugin registry is not in its public types.
      const registry = (app as unknown as { plugins: { plugins: Record<string, { settings: { bridgeUrl: string }; saveSettings(): Promise<void> }> } }).plugins;
      const plugin = registry.plugins["onprem-jarvis-voice"];
      plugin.settings.bridgeUrl = url;
      await plugin.saveSettings();
    }, STUB_URL);
    await browser.executeObsidianCommand("onprem-jarvis-voice:open");
    // The stub's history outlives a run: start this one in a session of its own.
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Jarvis: Ready");
    await browser.executeObsidian(({ app }) => {
      const view = app.workspace.getLeavesOfType("onprem-jarvis-voice")[0].view as unknown as { client: { controller: { endSession(): void } } };
      view.client.controller.endSession();
    });
  });

  it("connects to the bridge", async function () {
    await expect(browser.$(".jarvis-status")).toHaveText("Jarvis: Ready");
    await expect(browser.$(".jarvis-main")).toHaveText("Start talking");
    await expect(browser.$(".jarvis-main")).toBeEnabled();
    await expect(browser.$(".jarvis-hint")).toHaveText("Tap Start talking, or type a message");
  });

  it("mutes the mic and turns the voice off, and back", async function () {
    await click(".jarvis-mute");
    await expect(browser.$(".jarvis-mute")).toHaveAttribute("aria-pressed", "true");
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Jarvis: Mic muted");
    await click(".onprem-jarvis-voice");
    await expect(browser.$(".onprem-jarvis-voice")).toHaveAttribute("aria-label", "Turn voice on");

    // Both are saved settings: put them back for the rest of the run.
    await click(".jarvis-mute");
    await click(".onprem-jarvis-voice");
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Jarvis: Ready");
    await expect(browser.$(".onprem-jarvis-voice")).toHaveAttribute("aria-label", "Turn voice off");
  });

  it("runs a text turn and offers the reply again", async function () {
    await browser.$(".jarvis-form textarea").setValue("hello");
    await browser.$(".jarvis-form button").click();

    await expect(browser.$(".jarvis-user .jarvis-entry-text")).toHaveText("hello");
    await expect(browser.$(".jarvis-agent .jarvis-entry-text")).toHaveText("You said: hello. This is the stub bridge.");
    await expect(browser.$(".jarvis-card")).toBeDisplayed();
    await expect(browser.$(".jarvis-status")).toHaveText(expect.stringMatching(/^Jarvis: (Ready|Reply ready)/));
  });

  // The box was an `<input>` until 2026-11-12, which cannot hold a newline at
  // all (plan-composer-multiline). Enter sends on a computer; on a phone it
  // adds a line instead, because a touch keyboard has no Shift and sending
  // on Return would leave no way to type a second line.
  it("grows for a second line, and sends it with its newline", async function () {
    const box = browser.$(".jarvis-form textarea");
    await box.click();
    const oneRow = await box.getSize("height");

    await browser.keys("first");
    await browser.keys([Key.Shift, Key.Enter]);
    await browser.keys("second");

    expect(await box.getSize("height")).toBeGreaterThan(oneRow);
    await expect(box).toHaveValue("first\nsecond");

    // Obsidian knows which host it is on, and the plug-in asks it.
    const phone = await browser.executeObsidian(({ obsidian }) => obsidian.Platform.isMobile);
    await browser.keys(Key.Enter);
    if (phone) {
      // The rule being checked is that Return does not SEND on a phone;
      // whether it also inserts a newline is the browser's own default, and
      // not something this plug-in decides. The Send button is the way.
      await expect(browser.$(".jarvis-user .jarvis-entry-text")).not.toHaveText("first\nsecond");
      await click(".jarvis-form button");
    }

    await expect(browser.$(".jarvis-user .jarvis-entry-text")).toHaveText("first\nsecond");
    // Sent and cleared, so it is back to one row.
    await browser.waitUntil(async () => (await box.getSize("height")) === oneRow);
  });

  it("adds the open note to the next turn", async function () {
    await browser.executeObsidian(async ({ app }) => {
      await app.workspace.openLinkText("Projects/Jarvis.md", "", false);
    });
    await browser.executeObsidianCommand("onprem-jarvis-voice:attach-note");

    // On a phone the panel is a drawer, closed again by opening the note: read
    // the chip whether or not it is on screen.
    await expect(browser.$(".jarvis-chip")).toHaveElementProperty("textContent", "Jarvis.md");
    await expect(browser.$(".jarvis-chip")).toHaveAttribute("title", "/stub/vault/Projects/Jarvis.md");
  });

  it("keeps the note on the message it was sent with", async function () {
    // Sent through the panel's client: re-opening the drawer after a note was
    // opened leaves emulateMobile's screen blank, though the phone shows it.
    await sendText("What's in it?");

    await expect(browser.$(".jarvis-tray")).not.toHaveChildren();
    // Only this message was sent with a note.
    await expect(browser.$(".jarvis-user .jarvis-entry-file")).toHaveElementProperty("textContent", "Jarvis.md");
    await expect(browser.$(".jarvis-user .jarvis-entry-file")).toHaveAttribute("title", "/stub/vault/Projects/Jarvis.md");
  });

  it("offers the open note, and adds it", async function () {
    // Projects/Jarvis.md is still open, and its turn has been sent.
    await expect(browser.$(".jarvis-offer")).toHaveElementProperty("textContent", "Add Jarvis.md");
    await click(".jarvis-offer");

    await expect(browser.$(".jarvis-chip")).toHaveAttribute("title", "/stub/vault/Projects/Jarvis.md");
    await expect(browser.$(".jarvis-offer")).not.toBeDisplayed();
    await click(".jarvis-chip button");
    await expect(browser.$(".jarvis-tray")).not.toHaveChildren();
  });

  it("chats about a note from its menu, the cursor in the text box", async function () {
    await browser.executeObsidian(({ app, obsidian }) => {
      const menu = new obsidian.Menu();
      app.workspace.trigger("file-menu", menu, app.vault.getAbstractFileByPath("Welcome.md"), "file-explorer");
      const items = (menu as unknown as { items: { titleEl: HTMLElement; callback(): void }[] }).items;
      items.find((item) => item.titleEl.textContent === "Chat about this with Jarvis")!.callback();
    });

    await expect(browser.$(".jarvis-chip")).toHaveAttribute("title", "/stub/vault/Welcome.md");
    // emulateMobile draws a drawer reopened after a note as blank (see
    // TESTING.md), so the box can't take focus there; the phone check covers it.
    const mobile = await browser.executeObsidian(({ app }) => (app as unknown as { isMobile: boolean }).isMobile);
    if (!mobile) {
      await browser.waitUntil(() => browser.execute(() => document.activeElement?.matches(".jarvis-form textarea") ?? false));
    }
    await click(".jarvis-chip button");
  });

  it("quotes the selected text into the next typed message", async function () {
    await browser.executeObsidian(async ({ app, obsidian }) => {
      await app.workspace.openLinkText("Projects/Jarvis.md", "", false);
      const editor = app.workspace.getActiveViewOfType(obsidian.MarkdownView)!.editor;
      editor.setSelection({ line: 2, ch: 0 }, { line: 2, ch: editor.getLine(2).length });
    });
    await browser.executeObsidianCommand("onprem-jarvis-voice:chat-about-selection");

    await expect(browser.$(".jarvis-quote-text")).toHaveElementProperty("textContent", "“A note to attach.” from Jarvis.md");
    await expect(browser.$(".jarvis-chip")).toHaveAttribute("title", "/stub/vault/Projects/Jarvis.md");
    await submitText("What is this?");

    await browser.waitUntil(async () => (await entryTexts(".jarvis-user"))[0]?.startsWith("What is this?"));
    expect((await entryTexts(".jarvis-user"))[0]).toBe("What is this?\n\nAbout this passage from Jarvis.md:\n> A note to attach.");
    await expect(browser.$(".jarvis-quote")).not.toBeDisplayed();
    await expect(browser.$(".jarvis-main")).toHaveElementProperty("textContent", "Start talking");
  });

  it("goes by the name in its settings", async function () {
    const rename = (name: string) =>
      browser.executeObsidian(async ({ app }, value) => {
        const registry = (app as unknown as { plugins: { plugins: Record<string, { settings: { name: string }; saveSettings(): Promise<void> }> } }).plugins;
        const plugin = registry.plugins["onprem-jarvis-voice"];
        plugin.settings.name = value;
        await plugin.saveSettings();
      }, name);
    await rename("Friday");
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Friday: Ready");
    await expect(browser.$(".jarvis-probe")).not.toBeDisplayed();

    await rename("");
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Jarvis: Ready");
  });

  // Seen on the iPhone in 0.0.6: the keyboard covered the text box at the
  // panel's foot. It covers about the lower half of a phone screen.
  it("keeps the text box clear of the phone's keyboard", async function () {
    // A full conversation, sent through the panel's client: the box itself is
    // what is in question.
    await browser.executeObsidianCommand("onprem-jarvis-voice:open");
    for (let i = 0; i < 3; i++) {
      await sendText(`Question ${i}, long enough to wrap onto a second line on a phone.`);
      await expect(browser.$(".jarvis-main")).toHaveElementProperty("textContent", "Start talking");
    }
    const { bottom, viewport } = await browser.execute(() => ({
      bottom: document.querySelector(".jarvis-form textarea")!.getBoundingClientRect().bottom,
      viewport: window.innerHeight,
    }));

    expect(bottom).toBeLessThan(viewport / 2);
  });

  // Seen on the iPhone in 0.0.7: a long path widened a message past the
  // panel's left edge, hiding the conversation.
  it("keeps every message inside the panel", async function () {
    await sendText(`See ${"very_long_unbroken_name_".repeat(8)}.md`);
    await expect(browser.$(".jarvis-main")).toHaveElementProperty("textContent", "Start talking");

    const outside = await browser.execute(() => {
      const panel = document.querySelector(".jarvis-entries")!.getBoundingClientRect();
      return [...document.querySelectorAll(".jarvis-entry")].filter((e) => {
        const box = e.getBoundingClientRect();
        return box.left < panel.left - 1 || box.right > panel.right + 1;
      }).length;
    });

    expect(outside).toBe(0);
  });

  it("starts a new session after asking", async function () {
    await browser.executeObsidianCommand("onprem-jarvis-voice:new-session");
    await click(".modal button.mod-cta");

    await expect(browser.$(".jarvis-entries")).not.toHaveChildren();
    await sendText("Fresh start");
    await expect(browser.$(".jarvis-main")).toHaveElementProperty("textContent", "Start talking");
    expect(await entryTexts(".jarvis-user")).toEqual(["Fresh start"]);
  });

  it("reads the conversation back when the panel opens again", async function () {
    await browser.executeObsidian(({ app }) => app.workspace.detachLeavesOfType("onprem-jarvis-voice"));
    await browser.executeObsidianCommand("onprem-jarvis-voice:open");

    await browser.waitUntil(async () => (await entryTexts(".jarvis-user")).includes("Fresh start"));
  });

  it("lists past sessions and reads one", async function () {
    await click(".jarvis-past-toggle");
    await browser.waitUntil(async () => (await browser.$$(".jarvis-past-item").length) >= 2);
    await expect(browser.$(".jarvis-past-item.is-current .jarvis-past-title")).toHaveElementProperty("textContent", "Fresh start");

    // The one before: the session this spec's first turns went to.
    await click(".jarvis-past-item:not(.is-current)");
    await expect(browser.$(".jarvis-past-reading .jarvis-past-title")).toHaveElementProperty("textContent", "hello");
    await browser.waitUntil(async () => (await entryTexts(".jarvis-user")).includes("What's in it?"));

    await click(".jarvis-past-toggle");
    await click(".jarvis-past-toggle");
    await expect(browser.$(".jarvis-past")).not.toHaveChildren();
    expect(await entryTexts(".jarvis-user")).toEqual(["Fresh start"]);
  });

  it("picks a skill for the next turn, and keeps it on the message", async function () {
    await browser.executeObsidianCommand("onprem-jarvis-voice:add-skill");
    await browser.waitUntil(async () => (await suggestions()).some((s) => s.startsWith("$github")));
    await browser.execute(() => {
      const item = [...document.querySelectorAll(".suggestion-item")].find((e) => e.textContent?.startsWith("$github"));
      (item as HTMLElement).click();
    });

    await expect(browser.$(".jarvis-chip-skill")).toHaveElementProperty("textContent", "$github");
    await sendText("Any open issues?");
    await expect(browser.$(".jarvis-tray")).not.toHaveChildren();
    await expect(browser.$(".jarvis-user .jarvis-entry-skill")).toHaveElementProperty("textContent", "$github");
  });

  // Seen on the iPhone on 2026-10-22: after a reply played, recordings caught
  // almost nothing until the panel reconnected.
  it("restarts its audio when the mic records nothing, keeping the turn's note", async function () {
    await browser.executeObsidian(({ app }, path) => {
      const view = app.workspace.getLeavesOfType("onprem-jarvis-voice")[0].view as unknown as {
        client: { controller: { dispatch(action: object): void } };
      };
      const stalled = { code: "mic_stalled", message: "Reload the page and tap again.", retryable: true };
      // What the core does for a stalled recording (`abandonStalledRecording`).
      for (const action of [
        { type: "turn.started", turn: "stalled-1", mode: "voice", skills: [], files: [path] },
        { type: "turn.aborted" },
        { type: "error.raised", error: stalled },
      ]) {
        view.client.controller.dispatch(action);
      }
    }, "/stub/vault/Projects/Jarvis.md");

    await browser.waitUntil(async () =>
      browser.execute(() => [...document.querySelectorAll(".notice")].some((n) => n.textContent?.includes("picked up nothing"))),
    );
    await expect(browser.$(".jarvis-chip")).toHaveElementProperty("textContent", "Jarvis.md");
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Jarvis: Ready");
    await expect(browser.$(".jarvis-error")).toHaveElementProperty("textContent", "");
  });

  // Seen on the iPhone with 0.0.12: a long name pushed the remove button off the screen.
  it("fits a long note's chip, remove button and all", async function () {
    await browser.executeObsidian(({ app }) => {
      const view = app.workspace.getLeavesOfType("onprem-jarvis-voice")[0].view as unknown as { attach(item: object): string | null };
      view.attach({ path: "Projects/andrej_karpathys_keynote_winner_pitches_at_uc_berkeley_ai_hackathon_2024_awards_ceremony.md", folder: false });
    });
    // The restart above left Jarvis.md in the tray.
    const chip = '.jarvis-chip[title$="_ceremony.md"]';
    await expect(browser.$(chip)).toHaveElementProperty("textContent", "andrej_karpathys_ke…_ceremony.md");

    const { button, tray } = await browser.execute((selector) => ({
      button: document.querySelector(`${selector} button`)!.getBoundingClientRect().right,
      tray: document.querySelector(".jarvis-tray-row")!.getBoundingClientRect().right,
    }), chip);
    expect(button).toBeLessThanOrEqual(tray + 1);
    await click(`${chip} button`);
    await expect(browser.$(chip)).not.toExist();
  });

  it("opens as a tab when the settings say so, and back in the sidebar", async function () {
    const openIn = (where: string) =>
      browser.executeObsidian(async ({ app }, value) => {
        const registry = (app as unknown as { plugins: { plugins: Record<string, { settings: { openIn: string }; saveSettings(): Promise<void>; movePanel(): Promise<void> }> } }).plugins;
        const plugin = registry.plugins["onprem-jarvis-voice"];
        plugin.settings.openIn = value;
        await plugin.saveSettings();
        await plugin.movePanel();
      }, where);
    const inMainArea = () =>
      browser.executeObsidian(({ app }) => {
        const leaves = app.workspace.getLeavesOfType("onprem-jarvis-voice");
        return leaves.length === 1 && leaves[0].getRoot() === app.workspace.rootSplit;
      });

    await openIn("tab");
    expect(await inMainArea()).toBe(true);
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Jarvis: Ready");

    await openIn("sidebar");
    expect(await inMainArea()).toBe(false);
    await expect(browser.$(".jarvis-status")).toHaveElementProperty("textContent", "Jarvis: Ready");
  });

  // Seen on the iPhone with 0.0.13: a long press shows iOS's own menu, not
  // Obsidian's, so a command is reached from the toolbar, which needs icons.
  it("gives every command an icon Obsidian has, for the phone's toolbar", async function () {
    const missing = await browser.executeObsidian(({ app, obsidian }) => {
      const icons = new Set(obsidian.getIconIds());
      const commands = (app as unknown as { commands: { commands: Record<string, { id: string; icon?: string }> } }).commands.commands;
      return Object.values(commands)
        .filter((c) => c.id.startsWith("onprem-jarvis-voice:") && !(c.icon && (icons.has(c.icon) || icons.has(`lucide-${c.icon}`))))
        .map((c) => c.id);
    });

    expect(missing).toEqual([]);
  });

  it("offers itself in a note's menu", async function () {
    const titles = await fileMenuTitles("Welcome.md");

    expect(titles).toEqual(expect.arrayContaining(["Chat about this with Jarvis", "Add to Jarvis's next turn"]));
  });

  // Attachments (plan-attachments, slice 7). The stub bridge declares a
  // store, so the paperclip shows and a picked file uploads.
  it("attaches a file through the paperclip and sends it with a message", async function () {
    await browser.executeObsidianCommand("onprem-jarvis-voice:open");
    await expect(browser.$(".jarvis-attach")).toBeDisplayed();

    // A real OS picker cannot be driven, so the file goes into the input the
    // button opens, which is the same path the picker ends in.
    const input = await browser.$(".jarvis-file-input");
    await input.addValue(await browser.uploadFile(join(import.meta.dirname, "../vault/Welcome.md")));

    await expect(browser.$('.jarvis-chip-upload[data-status="stored"]')).toExist();
    await submitText("what is in this?");

    await expect(browser.$(".jarvis-user .jarvis-entry-text")).toHaveText("what is in this?");
    await expect(browser.$(".jarvis-agent .jarvis-entry-text")).toHaveText(
      expect.stringContaining("Welcome.md"),
    );
    // Found on the iPhone in 0.0.15: the tray chip went with the message and
    // nothing on the screen said what had been sent.
    await expect(browser.$(".jarvis-user .jarvis-entry-upload")).toHaveText("Welcome.md");
  });

  it("takes an upload back out of the tray", async function () {
    const input = await browser.$(".jarvis-file-input");
    await input.addValue(await browser.uploadFile(join(import.meta.dirname, "../vault/Welcome.md")));
    await expect(browser.$('.jarvis-chip-upload[data-status="stored"]')).toExist();

    await click(".jarvis-chip-upload button");

    await expect(browser.$(".jarvis-chip-upload")).not.toExist();
  });
});
