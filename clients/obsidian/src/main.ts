/**
 * The Jarvis plug-in: registers the side panel, its commands and menu items,
 * and its settings.
 *
 * A second shell around the shared client core (`web/core`), talking to the
 * same bridge as the web page. The bridge must list Obsidian's origin in
 * `BRIDGE_ALLOWED_ORIGINS`; see this folder's README.
 */

import {
  App,
  Notice,
  Plugin,
  PluginSettingTab,
  Setting,
  TFile,
  TFolder,
  debounce,
  type TAbstractFile,
  type WorkspaceLeaf,
} from "obsidian";

import type { AttachSource, VaultItem } from "./attach";
import { HostLog } from "./host_log";
import { quoteOf } from "./quote";
import { SHARE_ACTION, shareRequest } from "./share";
import { bridgeUrlProblem, DEFAULT_SETTINGS, type JarvisSettings } from "./settings";
import { JarvisView, VIEW_TYPE } from "./view";

/** Typing in the settings reconnects once the typing stops, not on every key. */
const SETTINGS_DELAY_MS = 800;

function vaultItem(file: TAbstractFile): VaultItem {
  return { path: file.path, folder: file instanceof TFolder };
}

export default class JarvisPlugin extends Plugin {
  settings: JarvisSettings = { ...DEFAULT_SETTINGS };
  /**
   * Host events, from here and from every panel.
   *
   * Made before anything else happens: `plugin.loaded` is logged long before
   * a panel has a connection to ship it, and `HostLog` holds it until one
   * has (`host_log.ts`).
   */
  private readonly host = new HostLog();
  private readonly applySettings = debounce(() => this.forEachView((view) => view.applySettings()), SETTINGS_DELAY_MS, true);

  async onload(): Promise<void> {
    const started = Date.now();
    this.settings = { ...DEFAULT_SETTINGS, ...((await this.loadData()) as Partial<JarvisSettings> | null) };
    this.registerView(VIEW_TYPE, (leaf) => {
      const view = new JarvisView(leaf, () => this.settings, this.host);
      view.setOpenNote(this.openNote());
      return view;
    });
    this.addRibbonIcon("mic", "Open Jarvis", () => {
      this.host.event("web.host.ribbon.tapped");
      void this.openView();
    });
    this.addCommand({
      id: "open",
      icon: "mic",
      name: "Open panel",
      callback: () => {
        this.invoked("open");
        void this.openView();
      },
    });
    this.addCommand({
      id: "attach-note",
      icon: "paperclip",
      name: "Add this note to the next turn",
      checkCallback: (checking) => {
        const file = this.app.workspace.getActiveFile();
        if (!file) return false;
        if (!checking) {
          this.invoked("attach-note");
          void this.attach(file, "command");
        }
        return true;
      },
    });
    this.addCommand({
      id: "chat-about-note",
      icon: "message-circle",
      name: "Chat about this note",
      checkCallback: (checking) => {
        const file = this.app.workspace.getActiveFile();
        if (!file) return false;
        if (!checking) {
          this.invoked("chat-about-note");
          void this.chatAbout(file, "command");
        }
        return true;
      },
    });
    // On a phone the editor menu is out of reach (a long press shows iOS's own
    // menu); the icon makes this command a button for Obsidian's toolbar.
    this.addCommand({
      id: "chat-about-selection",
      icon: "text-quote",
      name: "Chat about the selected text",
      editorCheckCallback: (checking, editor, view) => {
        const selection = editor.getSelection();
        if (!view.file || !selection.trim()) return false;
        if (!checking) {
          this.invoked("chat-about-selection");
          void this.chatAboutSelection(selection, view.file);
        }
        return true;
      },
    });
    this.addCommand({
      id: "add-skill",
      icon: "sparkles",
      name: "Add a skill to the next turn",
      callback: () => {
        this.invoked("add-skill");
        void this.openView().then((view) => view?.pickSkill());
      },
    });
    this.addCommand({
      id: "new-session",
      icon: "plus-circle",
      name: "New session",
      callback: () => {
        this.invoked("new-session");
        void this.openView().then((view) => view?.confirmNewSession());
      },
    });
    // The iOS share sheet lists app extensions, which only Obsidian itself
    // could ship, so a plug-in cannot be a share target. It can answer a URL,
    // and Shortcuts can both take a share and open one: the Shortcut saves
    // the file into the vault and opens this (clients/obsidian/README.md).
    this.registerObsidianProtocolHandler(SHARE_ACTION, (params) => {
      void this.attachShared(params);
    });
    this.registerEvent(
      this.app.workspace.on("file-menu", (menu, file) => {
        menu.addItem((item) =>
          item
            .setTitle("Chat about this with Jarvis")
            .setIcon("message-circle")
            .onClick(() => {
              this.host.event("web.host.menu.invoked", { action: "chat-about-note", mode: "file" });
              void this.chatAbout(file, "menu");
            }),
        );
        menu.addItem((item) =>
          item
            .setTitle("Add to Jarvis's next turn")
            .setIcon("mic")
            .onClick(() => {
              this.host.event("web.host.menu.invoked", { action: "attach-note", mode: "file" });
              void this.attach(file, "menu");
            }),
        );
      }),
    );
    this.registerEvent(
      this.app.workspace.on("editor-menu", (menu, editor, info) => {
        const selection = editor.getSelection();
        const file = info.file;
        if (!file || !selection.trim()) return;
        menu.addItem((item) =>
          item
            .setTitle("Chat about this selection with Jarvis")
            .setIcon("message-circle")
            .onClick(() => {
              this.host.event("web.host.menu.invoked", { action: "chat-about-selection", mode: "editor" });
              void this.chatAboutSelection(selection, file);
            }),
        );
      }),
    );
    this.registerEvent(
      this.app.workspace.on("file-open", (file) => {
        // Switching to the panel in a tab opens no file: keep offering the note before it.
        if (file === null && this.app.workspace.getActiveViewOfType(JarvisView)) return;
        const note = file instanceof TFile ? vaultItem(file) : null;
        this.forEachView((view) => view.setOpenNote(note));
      }),
    );
    this.addSettingTab(new JarvisSettingTab(this.app, this));
    this.host.event("web.host.plugin.loaded", { ms: Date.now() - started });
  }

  onunload(): void {
    // Obsidian keeps no count for us, and a second panel is a layout the e2e
    // specs never run: how many were open is worth the field.
    this.host.event("web.host.plugin.unloaded", { open: this.app.workspace.getLeavesOfType(VIEW_TYPE).length });
  }

  /**
   * One of the plug-in's commands ran.
   *
   * The command palette, a hotkey and the phone's toolbar all look the same
   * from here: Obsidian does not say which fired it. The id is ours, not the
   * user's, so it travels.
   */
  private invoked(command: string): void {
    this.host.event("web.host.command.invoked", { action: command });
  }

  async saveSettings(): Promise<void> {
    await this.saveData(this.settings);
    this.applySettings();
  }

  /** The open panel's status line, or why there is none. */
  connectionStatus(): string {
    let status = "The Jarvis panel isn't open.";
    this.forEachView((view) => (status = view.statusText));
    return status;
  }

  /** Move an open panel to where the settings now say it opens. */
  async movePanel(): Promise<void> {
    const open = this.app.workspace.getLeavesOfType(VIEW_TYPE).length > 0;
    this.app.workspace.detachLeavesOfType(VIEW_TYPE);
    if (open) await this.openView();
  }

  /** Reconnect every open panel now. */
  reconnect(): void {
    this.forEachView((view) => view.reconnect());
  }

  private forEachView(each: (view: JarvisView) => void): void {
    for (const leaf of this.app.workspace.getLeavesOfType(VIEW_TYPE)) {
      if (leaf.view instanceof JarvisView) each(leaf.view);
    }
  }

  /** The note open in the editor, if it is one the panel can offer. */
  private openNote(): VaultItem | null {
    const file = this.app.workspace.getActiveFile();
    return file instanceof TFile ? vaultItem(file) : null;
  }

  /** Open the panel and put `file` in its tray, or say why not. */
  private async attach(file: TAbstractFile, action: AttachSource): Promise<JarvisView | null> {
    const view = await this.openView();
    const problem = view ? view.attach(vaultItem(file), action) : "The Jarvis panel didn't open.";
    new Notice(problem ?? `Added ${file.name} to the next turn.`);
    return problem ? null : view;
  }

  /**
   * Attach the file an `obsidian://` link names, from the share sheet.
   *
   * The link is from outside Obsidian, so what it names is checked
   * (`share.ts`) before anything is read.
   */
  private async attachShared(params: Record<string, string>): Promise<void> {
    this.host.event("web.host.command.invoked", { action: SHARE_ACTION });
    const result = shareRequest(params, {
      files: this.app.vault.getFiles().map((file) => file.path),
      modified: (path) => this.app.vault.getFileByPath(path)?.stat.mtime ?? 0,
    });
    if ("problem" in result) {
      new Notice(result.problem);
      return;
    }
    const file = this.app.vault.getFileByPath(result.path);
    if (file === null) {
      new Notice(`This vault has no "${result.path}".`);
      return;
    }
    (await this.attach(file, "share"))?.focusText();
  }

  /** Put `file` in the tray and the cursor in the text box, ready to ask about it. */
  private async chatAbout(file: TAbstractFile, action: AttachSource): Promise<void> {
    (await this.attach(file, action))?.focusText();
  }

  /** Quote `selection` into the next typed message, with its note in the tray. */
  private async chatAboutSelection(selection: string, file: TFile): Promise<void> {
    const quote = quoteOf(selection, file.name);
    const view = await this.openView();
    if (!quote || !view) return;
    const problem = view.quoteSelection(quote, vaultItem(file));
    // The quote still goes with the message; only the note could not.
    if (problem) new Notice(problem);
    view.focusText();
  }

  private async openView(): Promise<JarvisView | null> {
    const { workspace } = this.app;
    let leaf: WorkspaceLeaf | null = workspace.getLeavesOfType(VIEW_TYPE)[0] ?? null;
    if (!leaf) {
      leaf = this.settings.openIn === "tab" ? workspace.getLeaf("tab") : workspace.getRightLeaf(false);
      await leaf?.setViewState({ type: VIEW_TYPE, active: true });
    }
    if (!leaf) return null;
    await workspace.revealLeaf(leaf);
    return leaf.view instanceof JarvisView ? leaf.view : null;
  }
}

class JarvisSettingTab extends PluginSettingTab {
  private statusTimer: number | null = null;

  constructor(
    app: App,
    private readonly plugin: JarvisPlugin,
  ) {
    super(app, plugin);
  }

  display(): void {
    const { containerEl, plugin } = this;
    containerEl.empty();
    const url = new Setting(containerEl).setName("Bridge URL");
    const describeUrl = (value: string) =>
      url.setDesc(bridgeUrlProblem(value) ?? "Your bridge's address, e.g. https://bridge.your-tailnet.ts.net");
    describeUrl(plugin.settings.bridgeUrl);
    url.addText((text) =>
      text
        .setPlaceholder("https://…")
        .setValue(plugin.settings.bridgeUrl)
        .onChange(async (value) => {
          plugin.settings.bridgeUrl = value.trim();
          describeUrl(plugin.settings.bridgeUrl);
          await plugin.saveSettings();
        }),
    );
    const status = new Setting(containerEl)
      .setName("Connection")
      .addButton((button) => button.setButtonText("Reconnect").onClick(() => plugin.reconnect()));
    const showStatus = () => status.setDesc(plugin.connectionStatus());
    showStatus();
    this.stopStatus();
    this.statusTimer = window.setInterval(showStatus, 1000);

    new Setting(containerEl)
      .setName("Open the panel in")
      .setDesc("A tab fills the screen on a phone, and sits beside your notes on a computer.")
      .addDropdown((dropdown) =>
        dropdown
          .addOptions({ sidebar: "The right sidebar", tab: "A tab" })
          .setValue(plugin.settings.openIn)
          .onChange(async (value) => {
            plugin.settings.openIn = value === "tab" ? "tab" : "sidebar";
            await plugin.saveSettings();
            await plugin.movePanel();
          }),
      );
    new Setting(containerEl)
      .setName("Assistant's name")
      .setDesc("What the panel calls the assistant.")
      .addText((text) =>
        text
          .setPlaceholder("Jarvis")
          .setValue(plugin.settings.name)
          .onChange(async (value) => {
            plugin.settings.name = value.trim();
            await plugin.saveSettings();
          }),
      );
    new Setting(containerEl)
      .setName("Show the device check")
      .setDesc("Lists what this device can do (microphone, recording, playback) at the foot of the panel.")
      .addToggle((toggle) =>
        toggle.setValue(plugin.settings.deviceCheck).onChange(async (value) => {
          plugin.settings.deviceCheck = value;
          await plugin.saveSettings();
        }),
      );
  }

  hide(): void {
    this.stopStatus();
  }

  private stopStatus(): void {
    if (this.statusTimer !== null) window.clearInterval(this.statusTimer);
    this.statusTimer = null;
  }
}
