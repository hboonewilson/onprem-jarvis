/**
 * The Jarvis side panel (plan-obsidian-plugin, slices 0-4).
 *
 * The status and a hint, the sentence being spoken, one main control (talk,
 * done talking, interrupt or play reply, as the core's `mainAction` decides)
 * with mic-mute and voice toggles, the skills and notes for the next turn with
 * an offer of the open note, a quoted selection waiting for a typed message,
 * a text box, the reply card, the conversation with its New session and Past
 * sessions buttons, and (if the settings ask) what this host can do.
 */

import { App, ItemView, Modal, Notice, Platform, Setting, SuggestModal, setIcon, type WorkspaceLeaf } from "obsidian";
import { createClient, touchKeyboard, type Client, type CoreFile, type State } from "jarvis-core";
import { wireComposer } from "jarvis-composer-box";

import { attachFields, noteOffer, noteRoute, type AttachSource, type VaultItem } from "./attach";
import { panel, type Panel } from "./panel";
import { RestartGate } from "./restart";
import { quotePreview, withQuote, type Quote } from "./quote";
import { bridgeUrlProblem, type JarvisSettings } from "./settings";
import { skillPicker, type SkillOption } from "./skills";
import { HostLog } from "./host_log";
import { withHostLogging } from "./host_platform";
import { KeyboardWatch } from "./keyboard";
import { obsidianPlatform } from "./platform";
import { describeProbe, probe, probeFields } from "./probe";

export const VIEW_TYPE = "onprem-jarvis-voice";

/**
 * A host `File` as the client core's file-like `{name, size, slice}`.
 *
 * The core touches no host API, so each shell adapts its own files; this is
 * the same shape `web/main.js` builds.
 */
/** Whether a drag carries files at all, rather than text or an internal path. */
const hasFiles = (transfer: DataTransfer | null): boolean => [...(transfer?.types ?? [])].includes("Files");

function hostFile(file: File, directory = false): CoreFile {
  return {
    name: file.name,
    size: file.size,
    directory,
    slice: (from, to) => ({
      bytes: async () => {
        const part = file.slice(from, to);
        // `Blob.bytes` is recent; the web view on an older iOS has only this.
        const reader = part as Blob & { bytes?: () => Promise<Uint8Array> };
        return reader.bytes ? reader.bytes() : new Uint8Array(await part.arrayBuffer());
      },
    }),
  };
}

/**
 * A paste or a drop as log fields: how many files, how big, and what kind.
 *
 * Never a file name (AGENTS.md section 5). One MIME type for the lot: a
 * paste is one kind of thing, and `SHIPPED_FIELDS` keeps a single scalar.
 */
function fileFields(files: readonly File[]): { files: number; bytes: number; mime: string } {
  return {
    files: files.length,
    bytes: files.reduce((total, file) => total + file.size, 0),
    mime: files[0]?.type || "unknown",
  };
}

/** How long `focusText` waits for the text box to show: 20 × 50 ms. */
const FOCUS_TRIES = 20;
const FOCUS_WAIT_MS = 50;

export class JarvisView extends ItemView {
  private client: Client | null = null;
  private readonly page = { hides: 0 };
  private statusEl!: HTMLElement;
  private hintEl!: HTMLElement;
  private captionEl!: HTMLElement;
  private muteButton!: HTMLButtonElement;
  private voiceButton!: HTMLButtonElement;
  /** The error a restart was last made for, so one stall restarts once. */
  private readonly restarts = new RestartGate();
  private mainButton!: HTMLButtonElement;
  private entriesEl!: HTMLElement;
  private errorEl!: HTMLElement;
  private cardEl!: HTMLElement;
  private cardTitleEl!: HTMLElement;
  private cardExcerptEl!: HTMLElement;
  private cardButton!: HTMLButtonElement;
  private trayEl!: HTMLElement;
  private headerTitleEl!: HTMLElement;
  private newButton!: HTMLButtonElement;
  private pastButton!: HTMLButtonElement;
  private pastEl!: HTMLElement;
  private offerButton!: HTMLButtonElement;
  private quoteEl!: HTMLElement;
  private quoteTextEl!: HTMLElement;
  private inputEl!: HTMLTextAreaElement;
  private attachButton!: HTMLButtonElement;
  private probeEl!: HTMLElement;
  /** The settings the open connection was made with. */
  private connectedWith: Pick<JarvisSettings, "bridgeUrl" | "name"> | null = null;
  /** The note open in the editor, offered for the next turn. */
  private openNote: VaultItem | null = null;
  /** A selection waiting for the next typed message. */
  private quote: Quote | null = null;
  /** The phone's keyboard, which moves the layout (`keyboard.ts`). */
  private readonly keyboard = new KeyboardWatch();
  /** When the panel opened, for how long it was open. */
  private openedAt = 0;
  /** Whether host events are going out, so one connection opens the log once. */
  private shipping = false;

  constructor(
    leaf: WorkspaceLeaf,
    private readonly settings: () => JarvisSettings,
    private readonly host: HostLog,
  ) {
    super(leaf);
  }

  getViewType(): string {
    return VIEW_TYPE;
  }

  getDisplayText(): string {
    return "Jarvis";
  }

  getIcon(): string {
    return "mic";
  }

  async onOpen(): Promise<void> {
    this.openedAt = Date.now();
    this.build();
    this.host.event("web.host.panel.opened", { mode: this.panelMode() });
    this.watchKeyboard();
    // Obsidian cannot be reloaded on return as the web page is, so the core
    // holds a reply that reaches it in the background for the reply card.
    this.registerDomEvent(document, "visibilitychange", () => {
      if (document.hidden) this.page.hides += 1;
      this.client?.controller.setHostVisible(!document.hidden);
    });
    this.connect();
  }

  async onClose(): Promise<void> {
    // Logged before the client closes: afterwards there is no socket to carry it.
    this.host.event("web.host.panel.closed", { ms: Date.now() - this.openedAt });
    this.client?.close();
    this.client = null;
    this.host.close();
    this.shipping = false;
  }

  /**
   * Where the panel is: a tab, or one of the sidebars.
   *
   * A tab fills a phone's screen and a sidebar is a drawer over it, which is
   * most of the difference between the two layouts the e2e specs test.
   */
  private panelMode(): string {
    const root = this.leaf.getRoot();
    const { leftSplit, rightSplit } = this.app.workspace;
    return root === leftSplit || root === rightSplit ? "sidebar" : "tab";
  }

  /**
   * The phone's keyboard, from the visual viewport (`keyboard.ts`).
   *
   * `registerDomEvent` takes an element, a document or a window, and the
   * visual viewport is none of the three, so the listener is unregistered by
   * hand when the view closes.
   */
  private watchKeyboard(): void {
    const viewport = this.containerEl.win.visualViewport;
    if (viewport === null) return;
    const measure = (): void => {
      const changed = this.keyboard.measure(this.containerEl.win.innerHeight, viewport.height);
      if (changed !== null) this.host.event(`web.host.keyboard.${changed}`);
    };
    viewport.addEventListener("resize", measure);
    this.register(() => viewport.removeEventListener("resize", measure));
  }

  /** Drop the connection and open one to the bridge URL now in the settings. */
  reconnect(): void {
    this.client?.close();
    this.client = null;
    this.host.close();
    this.shipping = false;
    this.connect();
  }

  /** Follow changed settings, reconnecting only if the connection's own changed. */
  applySettings(): void {
    const { bridgeUrl, name, deviceCheck } = this.settings();
    this.probeEl.toggle(deviceCheck);
    if (bridgeUrl !== this.connectedWith?.bridgeUrl || name !== this.connectedWith?.name) this.reconnect();
  }

  /** What the panel's status line says, for the settings tab. */
  get statusText(): string {
    return this.statusEl.getText();
  }

  /** Put the cursor in the text box, to ask about what was just added. */
  focusText(): void {
    // On a phone the panel's drawer slides in first; a hidden box takes no focus.
    let tries = 0;
    const focus = () => {
      if (this.inputEl.offsetParent !== null) this.inputEl.focus();
      else if (++tries < FOCUS_TRIES) window.setTimeout(focus, FOCUS_WAIT_MS);
    };
    focus();
  }

  /** The note now open in the editor, or null; offered for the next turn. */
  setOpenNote(note: VaultItem | null): void {
    this.openNote = note;
    if (this.client) this.drawOffer(this.client.controller.state);
  }

  /**
   * Keep `quote` for the next typed message, and put its note in the tray.
   *
   * @returns Why the note could not be attached, or null.
   */
  quoteSelection(quote: Quote, note: VaultItem): string | null {
    this.quote = quote;
    this.host.event("web.host.quote.added", { chars: quote.text.length });
    this.drawQuote();
    return this.attach(note, "quote");
  }

  /**
   * Put a note or folder in the next turn's tray.
   *
   * @returns Why it could not be attached, or null.
   */
  attach(item: VaultItem, action: AttachSource = "command"): string | null {
    const state = this.client?.controller.state;
    if (!state?.ready) {
      this.host.event("web.host.note.attached", attachFields(action, null));
      return "Jarvis isn't connected yet. Try again in a moment.";
    }
    const route = noteRoute(state, item);
    this.host.event("web.host.note.attached", attachFields(action, route));
    if ("problem" in route) return route.problem;
    // A path when the bridge has this vault, so the agent reads the live file
    // and can write back to it; a copy otherwise (`attach.ts`).
    if (route.kind === "path") this.client?.controller.toggleFile(route.path);
    else if (route.kind === "upload") void this.uploadNote(item);
    return null;
  }

  /** Ask, then stop anything in flight and start a fresh conversation. */
  confirmNewSession(): void {
    if (!this.client) return;
    new NewSessionModal(this.app, this.client.controller.state.name, () => this.client?.controller.endSession()).open();
  }

  /** Pick skills for the next turn from the agent's list. */
  pickSkill(): void {
    const controller = this.client?.controller;
    if (!controller) return;
    controller.requestSkills();
    new SkillModal(this.app, () => skillPicker(controller.state), (name) => controller.toggleSkill(name)).open();
  }

  /**
   * After a reply has played, the iPhone's next recording can capture almost
   * nothing until the client starts afresh (bridge log, 2026-10-22: stalls with
   * the app never hidden, gone after the panel reconnected). Start afresh,
   * keeping what was picked for the turn. `RestartGate` decides when, and is
   * asked on every draw so that the error going away arms it again.
   */
  private restartAudio(state: State): void {
    if (!this.restarts.needed(state.error)) return;
    const { turnSkills, turnFiles } = state;
    this.host.event("web.host.audio.restarted", {
      code: state.error?.code ?? "",
      files: turnFiles.length,
      skills: turnSkills.length,
    });
    new Notice(panel(state).error);
    window.setTimeout(() => {
      this.reconnect();
      const controller = this.client?.controller;
      for (const name of turnSkills) controller?.toggleSkill(name);
      for (const path of turnFiles) controller?.toggleFile(path);
    }, 0);
  }

  private connect(): void {
    const { bridgeUrl, name } = this.settings();
    this.connectedWith = { bridgeUrl, name };
    const problem = bridgeUrlProblem(bridgeUrl);
    if (problem) {
      this.statusEl.setText(problem);
      this.mainButton.disabled = true;
      return;
    }
    try {
      this.client = createClient({
        bridgeUrl,
        platform: withHostLogging(obsidianPlatform(window, this.app), this.host),
        page: this.page,
        name: name || undefined,
        onState: (state) => this.draw(state),
      });
    } catch (error) {
      this.statusEl.setText(`Bridge URL not usable: ${String(error)}`);
      return;
    }
    this.client.start();
  }

  private build(): void {
    const root = this.contentEl;
    root.empty();
    root.addClass("jarvis-view");
    this.statusEl = root.createDiv({ cls: "jarvis-status" });
    this.hintEl = root.createDiv({ cls: "jarvis-hint" });
    this.captionEl = root.createDiv({ cls: "jarvis-caption" });
    const controls = root.createDiv({ cls: "jarvis-controls" });
    // The core unlocks audio inside this tap; iOS refuses playback otherwise.
    this.mainButton = controls.createEl("button", { cls: "jarvis-main mod-cta" });
    this.mainButton.addEventListener("click", () => this.client?.controller.tapMain());
    this.muteButton = controls.createEl("button", { cls: "jarvis-toggle jarvis-mute" });
    this.muteButton.addEventListener("click", () => this.client?.controller.toggleMicMute());
    this.voiceButton = controls.createEl("button", { cls: "jarvis-toggle onprem-jarvis-voice" });
    this.voiceButton.addEventListener("click", () => this.client?.controller.toggleVoice());
    // The tray and text box sit high: a phone's keyboard covers the lower
    // half of the screen, and covered them at the panel's foot (0.0.6).
    const tray = root.createDiv({ cls: "jarvis-tray-row" });
    this.trayEl = tray.createDiv({ cls: "jarvis-tray" });
    this.offerButton = tray.createEl("button", { cls: "jarvis-offer" });
    this.offerButton.addEventListener("click", () => {
      const state = this.client?.controller.state;
      const offer = state ? noteOffer(state, this.openNote) : null;
      this.host.event("web.host.note.attached", attachFields("offer", offer && { kind: "path", path: offer.path }));
      if (offer) this.client?.controller.toggleFile(offer.path);
    });
    const add = tray.createEl("button", { cls: "jarvis-add-skill", text: "Add a skill" });
    add.addEventListener("click", () => this.pickSkill());
    this.buildAttaching(tray);
    this.buildDropping(root);
    this.buildQuote(root);
    this.buildTextForm(root);
    this.errorEl = root.createDiv({ cls: "jarvis-error" });
    this.buildReplyCard(root);
    this.buildHeader(root);
    this.pastEl = root.createDiv({ cls: "jarvis-past" });
    this.entriesEl = root.createDiv({ cls: "jarvis-entries" });
    this.probeEl = root.createEl("details", { cls: "jarvis-probe" });
    this.probeEl.createEl("summary", { text: "What this device can do" });
    const found = probe(window);
    this.host.event("web.host.device.probed", probeFields(found));
    for (const line of describeProbe(found)) this.probeEl.createDiv({ text: line });
    this.probeEl.toggle(this.settings().deviceCheck);
    this.drawQuote();
  }

  private buildQuote(root: HTMLElement): void {
    this.quoteEl = root.createDiv({ cls: "jarvis-quote" });
    this.quoteTextEl = this.quoteEl.createDiv({ cls: "jarvis-quote-text" });
    this.quoteEl.createDiv({ cls: "jarvis-quote-note", text: "Sent with your next typed message" });
    const remove = this.quoteEl.createEl("button", { cls: "clickable-icon", attr: { "aria-label": "Remove the quote" } });
    setIcon(remove, "x");
    remove.addEventListener("click", () => {
      this.quote = null;
      this.host.event("web.host.quote.cleared", { action: "removed" });
      this.drawQuote();
    });
  }

  private buildReplyCard(root: HTMLElement): void {
    this.cardEl = root.createDiv({ cls: "jarvis-card" });
    this.cardTitleEl = this.cardEl.createDiv({ cls: "jarvis-card-title" });
    this.cardExcerptEl = this.cardEl.createDiv({ cls: "jarvis-card-excerpt" });
    this.cardButton = this.cardEl.createEl("button", { cls: "jarvis-card-play" });
    // Inside the tap: the core unlocks audio first, or iOS refuses to play.
    this.cardButton.addEventListener("click", () => this.client?.controller.playLastReply());
  }

  private buildHeader(root: HTMLElement): void {
    const header = root.createDiv({ cls: "jarvis-header" });
    this.headerTitleEl = header.createDiv({ cls: "jarvis-header-title" });
    this.newButton = header.createEl("button", { cls: "jarvis-new", text: "New session" });
    this.newButton.addEventListener("click", () => this.confirmNewSession());
    this.pastButton = header.createEl("button", { cls: "jarvis-past-toggle" });
    this.pastButton.addEventListener("click", () => this.client?.controller.togglePast());
  }

  private buildTextForm(root: HTMLElement): void {
    const form = root.createEl("form", { cls: "jarvis-form" });
    const input = (this.inputEl = form.createEl("textarea", { placeholder: "Type a message", attr: { rows: 1 } }));
    form.createEl("button", { text: "Send", type: "submit" });
    // A media query would do, but Obsidian knows whether it is running on a
    // phone, and getting this wrong there costs the user the second line.
    const composer = wireComposer({
      win: this.containerEl.win,
      box: input,
      form,
      touch: Platform.isMobile || touchKeyboard(this.containerEl.win),
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const text = input.value.trim();
      if (!text || !this.client) return;
      this.client.controller.sendText(this.quote ? withQuote(text, this.quote) : text);
      if (this.quote) this.host.event("web.host.quote.cleared", { action: "sent" });
      input.value = "";
      composer.fit();
      this.quote = null;
      this.drawQuote();
    });
  }

  private draw(state: State): void {
    this.shipHostLog(state);
    const shown = panel(state);
    this.statusEl.setText(shown.status);
    this.hintEl.setText(shown.hint);
    this.captionEl.setText(shown.caption);
    this.drawToggle(this.muteButton, shown.controls.micMuted ? "mic-off" : "mic", shown.controls.micMuted ? "Unmute microphone" : "Mute microphone", shown.controls.micMuted);
    this.drawToggle(this.voiceButton, shown.controls.voiceOn ? "volume-2" : "volume-x", shown.controls.voiceOn ? "Turn voice off" : "Turn voice on", !shown.controls.voiceOn);
    this.restartAudio(state);
    this.mainButton.setText(shown.main.label);
    this.mainButton.disabled = shown.main.disabled;
    this.mainButton.toggleClass("is-recording", shown.main.recording);
    this.errorEl.setText(shown.error);
    this.drawReplyCard(shown.card);
    this.drawTray(shown.chips, shown.trayLocked);
    this.attachButton.toggle(shown.attach);
    this.drawOffer(state);
    this.headerTitleEl.setText(shown.header.title);
    this.newButton.disabled = shown.header.newDisabled;
    this.pastButton.setText(shown.header.pastLabel);
    this.drawPast(shown.past);
    this.entriesEl.empty();
    for (const entry of shown.entries) {
      const row = this.entriesEl.createDiv({ cls: `jarvis-entry jarvis-${entry.role}` });
      row.createDiv({ cls: "jarvis-entry-text", text: entry.text });
      if (entry.note) row.createDiv({ cls: "jarvis-entry-note", text: entry.note });
      if (!entry.files && !entry.skills && !entry.attachments) continue;
      const chips = row.createDiv({ cls: "jarvis-entry-files" });
      for (const skill of entry.skills ?? []) chips.createSpan({ cls: "jarvis-entry-file jarvis-entry-skill", text: skill });
      for (const file of entry.files ?? []) chips.createSpan({ cls: "jarvis-entry-file", text: file.name, attr: { title: file.path } });
      // An upload has no path to show: the bridge holds the copy, and deletes
      // it when the session ends.
      for (const up of entry.attachments ?? []) chips.createSpan({ cls: "jarvis-entry-file jarvis-entry-upload", text: up.name });
    }
  }

  /**
   * Host events go out while the connection is open, and wait while it is not.
   *
   * A frame sent on a closed socket is dropped (`web/core/transport.js`), so
   * `HostLog` buffers instead and flushes here.
   */
  private shipHostLog(state: State): void {
    const open = state.connection === "open";
    if (open === this.shipping) return;
    this.shipping = open;
    if (open && this.client) this.host.open(this.client.log);
    else this.host.close();
  }

  private drawTray(chips: Panel["chips"], locked: boolean): void {
    this.trayEl.empty();
    for (const { kind, key, name, status, percent } of chips) {
      const chip = this.trayEl.createDiv({ cls: `jarvis-chip jarvis-chip-${kind}`, attr: { title: key } });
      chip.toggleClass("is-locked", locked);
      if (kind === "upload") {
        chip.dataset.status = status;
        chip.style.setProperty("--sent", String(percent));
      }
      chip.createSpan({ text: name });
      if (locked) continue;
      const remove = chip.createEl("button", { cls: "clickable-icon", attr: { "aria-label": "Remove" } });
      setIcon(remove, "x");
      remove.addEventListener("click", () => this.removeChip(kind, key));
    }
  }

  /** Take one chip out of the tray, whichever kind it is. */
  private removeChip(kind: Panel["chips"][number]["kind"], key: string): void {
    const controller = this.client?.controller;
    if (kind === "skill") controller?.removeSkill(key);
    else if (kind === "upload") controller?.removeAttachment(key);
    else controller?.removeFile(key);
  }

  /**
   * The paperclip, and the hidden file input behind it.
   *
   * An `<input type="file">` is the only picker that works in both of
   * Obsidian's shells: Electron on a desktop, and a web view on a phone,
   * where it offers the photo library and the Files app.
   */
  private buildAttaching(tray: HTMLElement): void {
    this.attachButton = tray.createEl("button", { cls: "jarvis-attach", text: "Attach a file" });
    const input = tray.createEl("input", {
      type: "file",
      cls: "jarvis-file-input",
      attr: { multiple: true, "aria-hidden": "true", tabindex: -1 },
    });
    this.attachButton.addEventListener("click", () => input.click());
    input.addEventListener("change", () => {
      this.attachAll([...(input.files ?? [])]);
      // Cleared so picking the same file twice in a row still fires `change`.
      input.value = "";
    });
  }

  /**
   * A paste or a drop of files, anywhere in the panel.
   *
   * Dragging a note out of Obsidian's own file explorer is not a file drop —
   * it is an internal drag carrying a vault path, with no `File` behind it —
   * so it is not handled here. "Chat about this" and the open-note offer
   * already attach a vault note, and route it correctly (`attach.ts`).
   */
  private buildDropping(root: HTMLElement): void {
    root.addEventListener("paste", (event) => {
      const files = [...(event.clipboardData?.items ?? [])]
        .filter((item) => item.kind === "file")
        .map((item) => item.getAsFile())
        .filter((file): file is File => file !== null);
      // Text pasted alongside an image still belongs in the box.
      if (files.length === 0) return;
      this.host.event("web.host.paste.received", fileFields(files));
      this.attachAll(files);
    });
    root.addEventListener("dragover", (event) => {
      if (hasFiles(event.dataTransfer)) event.preventDefault();
    });
    root.addEventListener("drop", (event) => {
      if (!hasFiles(event.dataTransfer)) return;
      event.preventDefault();
      const files = [...(event.dataTransfer?.files ?? [])];
      this.host.event("web.host.drop.received", fileFields(files));
      this.attachAll(files);
    });
  }

  /** Offer every file in `files` for the next turn. */
  private attachAll(files: readonly File[]): void {
    for (const file of files) void this.client?.controller.attachFile(hostFile(file));
  }

  /**
   * Send a vault note's bytes, for a bridge that has no copy of this vault.
   *
   * Read whole and sliced in memory: `Vault.readBinary` has no range read, and
   * an attachment is bounded by the bridge's own per-file limit anyway.
   */
  private async uploadNote(item: VaultItem): Promise<void> {
    const file = this.app.vault.getFileByPath(item.path);
    if (file === null) return;
    const bytes = new Uint8Array(await this.app.vault.readBinary(file));
    await this.client?.controller.attachFile({
      name: file.name,
      size: bytes.length,
      directory: false,
      slice: (from: number, to: number) => ({ bytes: async () => bytes.subarray(from, to) }),
    });
  }

  private drawOffer(state: State): void {
    const offer = noteOffer(state, this.openNote);
    this.offerButton.toggle(offer !== null);
    if (offer) this.offerButton.setText(offer.label);
  }

  private drawQuote(): void {
    this.quoteEl.toggle(this.quote !== null);
    this.quoteTextEl.setText(this.quote ? quotePreview(this.quote) : "");
  }

  private drawToggle(button: HTMLButtonElement, icon: string, label: string, pressed: boolean): void {
    setIcon(button, icon);
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", String(pressed));
    button.toggleClass("is-active", pressed);
  }

  private drawPast(past: Panel["past"]): void {
    this.pastEl.empty();
    this.pastEl.toggle(past !== null);
    if (past === null) return;
    if (past.note) this.pastEl.createDiv({ cls: "jarvis-past-note", text: past.note });
    if (past.reading) {
      const banner = this.pastEl.createDiv({ cls: "jarvis-past-reading" });
      banner.createDiv({ cls: "jarvis-past-title", text: past.reading.title });
      banner.createDiv({ cls: "jarvis-past-meta", text: past.reading.when });
    }
    let day: string | null = null;
    for (const item of past.sessions) {
      if (item.day !== day) this.pastEl.createDiv({ cls: "jarvis-past-day", text: (day = item.day) });
      const row = this.pastEl.createEl("button", { cls: "jarvis-past-item" });
      row.toggleClass("is-current", item.current);
      row.createDiv({ cls: "jarvis-past-title", text: item.title });
      row.createDiv({ cls: "jarvis-past-meta", text: `${item.time} · ${item.turns}${item.current ? " · now" : ""}` });
      row.addEventListener("click", () => this.client?.controller.viewSession(item.key));
    }
  }

  private drawReplyCard(card: Panel["card"]): void {
    this.cardEl.toggle(card !== null);
    if (card === null) return;
    this.cardEl.toggleClass("is-missed", card.missed);
    this.cardTitleEl.setText(card.title);
    this.cardExcerptEl.setText(card.excerpt);
    this.cardButton.setText(card.button);
    this.cardButton.toggleClass("mod-cta", card.missed);
  }
}

/** "End this session?" as the web page asks it (`web/index.html`, `end-dialog`). */
class NewSessionModal extends Modal {
  constructor(
    app: App,
    private readonly name: string,
    private readonly onConfirm: () => void,
  ) {
    super(app);
  }

  onOpen(): void {
    this.titleEl.setText("Start a new session?");
    this.contentEl.createEl("p", {
      text: `This stops anything in progress and starts a fresh conversation. ${this.name} won't remember this one, but it stays in Past sessions.`,
    });
    new Setting(this.contentEl)
      .addButton((b) => b.setButtonText("Keep talking").onClick(() => this.close()))
      .addButton((b) =>
        b
          .setButtonText("New session")
          .setWarning()
          .onClick(() => {
            this.close();
            this.onConfirm();
          }),
      );
  }

  onClose(): void {
    this.contentEl.empty();
  }
}

/** The agent's skills, searchable; picking one puts it in the tray or takes it out. */
class SkillModal extends SuggestModal<SkillOption> {
  constructor(
    app: App,
    private readonly picker: () => ReturnType<typeof skillPicker>,
    private readonly onPick: (name: string) => void,
  ) {
    super(app);
    this.setPlaceholder("Add a skill to the next turn");
    this.emptyStateText = picker().note || "No skill matches.";
  }

  getSuggestions(query: string): SkillOption[] {
    const q = query.trim().toLowerCase();
    const { options, note } = this.picker();
    this.emptyStateText = note || "No skill matches.";
    return options.filter((o) => !o.disabled && (o.name.toLowerCase().includes(q) || o.description.toLowerCase().includes(q)));
  }

  renderSuggestion(option: SkillOption, el: HTMLElement): void {
    el.addClass("jarvis-skill-option");
    el.createDiv({ cls: "jarvis-skill-name", text: `$${option.name}${option.added ? " (added: pick to remove)" : ""}` });
    if (option.description) el.createDiv({ cls: "jarvis-skill-description", text: option.description });
  }

  onChooseSuggestion(option: SkillOption): void {
    this.onPick(option.name);
  }
}
