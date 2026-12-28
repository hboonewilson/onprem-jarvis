/**
 * The web page's shell: draws the client core's state into `index.html` and
 * wires the page's controls to the core's controller. Hardware- and
 * DOM-dependent; verified manually.
 */

import { PROTOCOL_VERSION, browserPlatform, createClient } from "./core/index.js";
import { ReturnReload, StaleReload, watchPage } from "./page.js";
import { Meter } from "./meter.js";
import { contextViewModel, renderContext } from "./context_view.js";
import { filesViewModel, renderFiles } from "./files_view.js";
import { pastViewModel, renderPast } from "./past_view.js";
import { followSwipe } from "./sheet.js";
import { render, viewModel } from "./views.js";
import { wireComposer } from "./composer_box.js";

/** Every element `render` and the wiring below touch, by its `data-role`. */
function findElements(doc) {
  return Object.fromEntries([...doc.querySelectorAll("[data-role]")].map((node) => [node.dataset.role, node]));
}

/** Web Audio for the waveform's real levels, or null where there is none. */
function meterFor(win, el, log) {
  const Context = win.AudioContext ?? win.webkitAudioContext;
  const Offline = win.OfflineAudioContext ?? win.webkitOfflineAudioContext;
  return new Meter({
    root: el.app,
    bars: [...el.app.querySelectorAll(".bar")],
    createContext: () => (Context ? new Context() : null),
    // Callback form: older WebKit's decodeAudioData returns no promise.
    decode: (buffer) => new Promise((resolve, reject) => new Offline(1, 1, 48000).decodeAudioData(buffer, resolve, reject)),
    requestFrame: (fn) => win.requestAnimationFrame(fn),
    cancelFrame: (id) => win.cancelAnimationFrame(id),
    log,
  });
}

/** Points the meter at the mic while recording and at the reply while it is spoken. */
function followLevels(meter, mic) {
  let following = null;
  return {
    stateChanged(state) {
      if (state.recording && following !== "mic" && mic.stream !== null) {
        meter.listen(mic.stream);
        following = "mic";
      } else if (!state.recording && !state.speaking && following !== null) {
        meter.stop();
        following = null;
      }
    },
    segmentStarted(segment, audio) {
      void meter.speak(segment, audio);
      following = "voice";
    },
  };
}

/** The sidebar's and the tray's taps and inputs, to the controller. */
function wireContext(el, controller) {
  const on = (role, event, handler) => el[role].addEventListener(event, handler);
  const target = (event, attribute) => event.target.closest(`[${attribute}]`);
  on("skills-refresh", "click", () => {
    if (controller.state.tab === "files") controller.syncFiles(controller.state.files.root, { fresh: true });
    else controller.requestSkills();
  });
  on("skills-filter", "input", () => controller.filterContext(el["skills-filter"].value));
  on("skills-list", "click", (event) => {
    const button = target(event, "data-skill");
    if (button !== null && !button.disabled) controller.toggleSkill(button.dataset.skill);
  });
  const unstage = (event) => {
    const button = target(event, "data-unstage");
    if (button === null) return;
    if (button.dataset.kind === "file") controller.removeFile(button.dataset.unstage);
    else if (button.dataset.kind === "upload") controller.removeAttachment(button.dataset.unstage);
    else controller.removeSkill(button.dataset.unstage);
  };
  on("tray-chips", "click", unstage);
  on("sheet-tray-chips", "click", unstage);
  on("sheet-tray-clear", "click", () => controller.clearTray());
  on("tab-skills", "click", () => controller.showTab("skills"));
  on("tab-files", "click", () => controller.showTab("files"));
  on("files-root", "change", () => controller.pickRoot(el["files-root"].value));
  on("files-list", "click", (event) => {
    const add = target(event, "data-add");
    if (add !== null) {
      if (!add.disabled) controller.toggleFile(add.dataset.add);
      return;
    }
    const main = target(event, "data-path");
    if (main === null || main.disabled) return;
    if (target(event, "data-kind").dataset.kind === "dir") controller.toggleFolder(main.dataset.path);
    else controller.toggleFile(main.dataset.path);
  });
  on("tray-clear", "click", () => controller.clearTray());
  on("sidebar-toggle", "click", () => controller.toggleSidebar());
  on("sidebar-btn", "click", () => controller.toggleSidebarSheet());
  on("sidebar-close", "click", () => controller.toggleSidebarSheet());
  on("composer-skills", "click", () => controller.toggleSidebarSheet());
  wireSheet(el, controller);
}

/**
 * The three ways to attach a file: the paperclip, a drop on the composer, and
 * a paste into the text box.
 *
 * Each one ends in `controller.attachFile`, which decides whether the file
 * can go (`core/attachment_controls.js`); this only turns a host event into
 * the `{name, size, directory, slice}` the core takes.
 */
function wireAttaching(el, controller) {
  const attach = (files) => {
    for (const file of files) void controller.attachFile(asFile(file));
  };
  el["composer-attach"].addEventListener("click", () => el["attach-input"].click());
  el["attach-input"].addEventListener("change", () => {
    attach(el["attach-input"].files);
    // Cleared so picking the same file twice in a row still fires `change`.
    el["attach-input"].value = "";
  });
  for (const name of ["dragover", "dragenter"]) {
    el.form.addEventListener(name, (event) => {
      if (!hasFiles(event.dataTransfer)) return;
      event.preventDefault(); // or the browser navigates to the file
      el.form.dataset.dropping = "true";
    });
  }
  for (const name of ["dragleave", "drop"]) {
    el.form.addEventListener(name, () => delete el.form.dataset.dropping);
  }
  el.form.addEventListener("drop", (event) => {
    if (!hasFiles(event.dataTransfer)) return;
    event.preventDefault();
    attach([...event.dataTransfer.items].map(folderOrFile).filter((file) => file !== null));
  });
  el.text.addEventListener("paste", (event) => {
    const files = [...(event.clipboardData?.items ?? [])]
      .filter((item) => item.kind === "file")
      .map((item) => item.getAsFile())
      .filter((file) => file !== null);
    // Text pasted alongside an image still belongs in the box.
    if (files.length > 0) attach(files);
  });
}

/** Whether a drag carries files at all, rather than selected text or a link. */
const hasFiles = (transfer) => [...(transfer?.types ?? [])].includes("Files");

/**
 * One dragged item as a file, or null if it is not one.
 *
 * A dragged folder arrives as an item whose entry is a directory and whose
 * `File` has size 0, which would upload as an empty file; it is marked so the
 * core can say what happened instead (`attachmentProblem`).
 */
function folderOrFile(item) {
  if (item.kind !== "file") return null;
  const file = item.getAsFile();
  if (file === null) return null;
  const entry = item.webkitGetAsEntry?.();
  return entry?.isDirectory ? { file, directory: true } : { file, directory: false };
}

/** A host `File` as the core's file-like: a name, a size and a way to read a slice. */
function asFile(picked) {
  const { file, directory = false } = picked instanceof Object && "file" in picked ? picked : { file: picked };
  return {
    name: file.name,
    size: file.size,
    directory,
    slice: (from, to) => ({ bytes: () => sliceBytes(file, from, to) }),
  };
}

/** A slice's bytes, through `arrayBuffer` where `Blob.bytes` is missing (Safari 17). */
async function sliceBytes(file, from, to) {
  const part = file.slice(from, to);
  return part.bytes ? part.bytes() : new Uint8Array(await part.arrayBuffer());
}

/** The phone's context sheet: the backdrop and a swipe down close it. */
function wireSheet(el, controller) {
  const close = () => {
    if (controller.state.sidebarOpen) controller.toggleSidebarSheet();
  };
  el["sidebar-backdrop"].addEventListener("click", close);
  const now = () => performance.now();
  followSwipe(el["sheet-grip"], el.sidebar, close, now);
  followSwipe(el["side-head"], el.sidebar, close, now);
}

/** Everything the page shows, from state. */
function renderAll(state, el) {
  render(viewModel(state), el);
  renderContext(contextViewModel(state), el);
  renderFiles(filesViewModel(state), el);
  renderPast(pastViewModel(state), el);
}

/** The controls' taps and inputs, to the controller. */
function wire(win, el, controller, meter) {
  const on = (role, event, handler) => el[role].addEventListener(event, handler);
  on("main", "click", () => {
    meter.unlock(); // inside the tap: iOS starts audio contexts only then
    void controller.tapMain();
  });
  on("reply-card-play", "click", () => {
    meter.unlock(); // as for the main button: inside the tap
    controller.playLastReply();
  });
  on("mic-mute", "click", () => controller.toggleMicMute());
  on("end", "click", () => el["end-dialog"].showModal());
  on("end-dialog", "close", () => {
    if (el["end-dialog"].returnValue === "end") void controller.endSession();
  });
  on("volume", "input", () => controller.setVolume(el.volume.value));
  on("voice-toggle", "click", () => controller.toggleVoice());
  on("transcript-toggle", "click", () => controller.toggleTranscript());
  on("past-toggle", "click", () => void controller.togglePast());
  on("past-list", "click", (event) => {
    const item = event.target.closest("[data-key]");
    if (item !== null) void controller.viewSession(item.dataset.key);
  });
  on("sheet", "click", () => controller.toggleSheet());
  on("sheet-close", "click", () => controller.toggleSheet());
  wireContext(el, controller);
  const composer = wireComposer({ win, box: el.text, form: el.form });
  wireAttaching(el, controller);
  on("form", "submit", (event) => {
    event.preventDefault();
    controller.sendText(el.text.value);
    el.text.value = "";
    composer.fit();
  });
}

/**
 * Boot the page: the client core (`core/`) does the work; this shell draws its
 * state and wires the page's controls to it. Hardware- and DOM-dependent;
 * verified manually.
 *
 * @param {Window} win The browser window.
 */
export function start(win) {
  const { document: doc, location } = win;
  const el = findElements(doc);
  const page = { hides: 0 };
  let levels;
  let reloader;
  let stale;
  const client = createClient({
    // The bridge serves this page, so it is wherever the page came from.
    bridgeUrl: location.origin,
    platform: browserPlatform(win),
    name: doc.title, // the bridge serves the page with its name as the title
    page,
    onStale: (peerVersion) => stale.peerSpeaks(peerVersion),
    onSegment: (segment, player) => levels.segmentStarted(player.segments[segment], player.audio),
    onState: (state) => {
      renderAll(state, el);
      levels.stateChanged(state);
      reloader.stateChanged(state);
    },
  });
  const { controller, mic, log } = client;
  reloader = new ReturnReload({ reload: () => location.reload(), log });
  stale = new StaleReload({ reload: () => location.reload(), log, ourVersion: PROTOCOL_VERSION });
  watchPage(doc, win, log, () => reloader.returned(controller.state), page);
  const meter = meterFor(win, el, log);
  levels = followLevels(meter, mic);
  wire(win, el, controller, meter);
  client.start();
}
