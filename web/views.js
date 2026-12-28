/**
 * What the page shows: the voice state, controls, transcript and errors, as in
 * the "Voice Agent" design (docs/plans/completed/plan-ui-overhaul.md).
 *
 * `viewModel(state)` is pure and decides everything; `render(vm, el)` only
 * copies it into the DOM. Text is set with `textContent`, never parsed as HTML,
 * because transcript and reply text are not ours.
 */

import { pathLabel } from "./context_view.js";
import { mainAction, replayableReply, voicePhase } from "./core/index.js";

const OFFLINE = {
  connecting: { label: "Connecting", hint: (name) => `Connecting to ${name}…`, connection: { text: "Connecting…", tone: "warn" } },
  reconnecting: { label: "Reconnecting", hint: "Connection lost — reconnecting…", connection: { text: "Reconnecting…", tone: "warn" } },
  closed: { label: "Disconnected", hint: "Reload the page to reconnect", connection: { text: "Offline", tone: "error" } },
};
const STARTING = { label: "Starting up", hint: (name) => `${name} is getting ready…`, connection: { text: "Starting up…", tone: "warn" } };
const CONNECTED = { text: "Connected", tone: "ok" };

const THINKING_HINTS = {
  receiving_audio: "Sending…",
  transcribing: "Transcribing…",
  agent_running: "Working on a reply",
};
/** The bridge's label while the agent runs a tool (`onprem_jarvis.bridge.turn.TOOLS_LABEL`). */
const TOOLS_LABEL = "Using tools…";

/** The main control's words, by `mainAction(state).action`. */
const MAIN_LABELS = { talk: "Start talking", send: "Done talking", replay: "Play reply", interrupt: "Interrupt" };
/** How much of a missed reply the card shows; the transcript has the rest. */
const CARD_EXCERPT_CHARS = 140;

/** The design's four states (Ready, Listening, Thinking, Speaking), with what to say in each phase. */
const PHASE_VIEWS = {
  offline: (state) => ({ mode: "ready", dim: true, ...OFFLINE[state.connection] }),
  starting: () => ({ mode: "ready", dim: true, ...STARTING }),
  listening: (state) => ({
    mode: "listening",
    label: "Listening",
    hint: state.micMuted ? "Your mic is muted" : "Go ahead — I’m listening",
  }),
  reply_blocked: () => ({ mode: "speaking", label: "Reply ready", hint: "Tap Play reply to hear it", caption: true }),
  speaking: () => ({ mode: "speaking", label: "Speaking", hint: "Tap to interrupt anytime", caption: true }),
  preparing: () => ({ mode: "thinking", label: "Preparing voice", hint: "Preparing voice…", dots: true, caption: true }),
  thinking: (state) => ({
    mode: "thinking",
    label: "Thinking",
    hint: state.label === TOOLS_LABEL ? TOOLS_LABEL : THINKING_HINTS[state.phase] ?? THINKING_HINTS.agent_running,
    dots: true,
  }),
  muted: () => ({ mode: "ready", label: "Ready", hint: "Your mic is muted — unmute to talk" }),
  missed: () => ({ mode: "ready", label: "Reply ready", hint: "This came in while you were away" }),
  ready: () => ({ mode: "ready", label: "Ready", hint: "Tap the mic and start talking" }),
};

function voiceState(state) {
  const main = mainAction(state);
  return { ...PHASE_VIEWS[voicePhase(state)](state), main: { ...main, label: MAIN_LABELS[main.action] } };
}

/** The opening of `text`, cut at a word, for the card. */
function excerpt(text) {
  if (text.length <= CARD_EXCERPT_CHARS) return text;
  const cut = text.slice(0, CARD_EXCERPT_CHARS);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(" "), 1)).trimEnd()}…`;
}

/**
 * The reply card: play the latest reply again, from the bridge. Big, with the
 * reply's opening, for a reply this page never played; else a small Replay
 * (docs/plans/completed/plan-persistent-turns.md, slice 2).
 */
function replyCardOf(state) {
  const replayable = replayableReply(state);
  if (replayable === null) return null;
  const { missed } = replayable;
  const reply = state.entries.findLast((e) => e.role === "agent" && e.turn === replayable.turn)?.text;
  return { missed, label: missed ? "Play reply" : "Replay", text: missed && reply ? excerpt(reply) : null };
}

/** The segment being spoken, as it is said; else the whole reply. */
function captionOf(state) {
  const spoken = state.speaking ? state.captions.texts[state.playingSegment] : undefined;
  return spoken ?? state.entries.findLast((e) => e.role === "agent")?.text ?? null;
}

function noteOf(entry) {
  if (entry.interrupted) return "interrupted";
  return entry.pending ? "typing…" : null;
}

function volumeOf({ volume, volumeControl }) {
  const on = volume > 0;
  const label = volumeControl === "toggle" ? (on ? "Voice on" : "Voice off") : "Agent volume";
  return { control: volumeControl, value: volume, on, label };
}

/**
 * Derive everything the page displays from state.
 *
 * @param {object} state From `state.js`.
 * @returns {object} The voice state, controls, transcript and error to show.
 */
export function viewModel(state) {
  const voice = voiceState(state);
  const usable = state.connection === "open" && state.ready;
  // Once the reply text is in, a typed message may start the next turn; it supersedes this one.
  const free = state.turn === null || state.answered;
  const blocked = state.error?.code === "playback_blocked";
  return {
    mode: voice.mode,
    dim: voice.dim === true,
    label: voice.label,
    // Some hints say the assistant's name, which is the bridge's.
    hint: typeof voice.hint === "function" ? voice.hint(state.name) : voice.hint,
    dots: voice.dots === true,
    caption: voice.caption ? captionOf(state) : null,
    connection: voice.connection ?? CONNECTED,
    main: voice.main,
    replyCard: replyCardOf(state),
    micMute: { pressed: state.micMuted, label: state.micMuted ? "Unmute microphone" : "Mute microphone" },
    end: { disabled: !usable },
    volume: volumeOf(state),
    transcript: {
      hidden: state.transcriptHidden,
      sheetOpen: state.sheetOpen,
      toggleLabel: state.transcriptHidden ? "Show transcript" : "Hide transcript",
    },
    send: { disabled: !usable || !free },
    error: state.error === null || blocked ? null : { text: state.error.message, retryable: state.error.retryable === true },
    // Reading a past session shows its turns; otherwise the current session's.
    entries: (state.past.viewing?.entries ?? state.entries).map((e) => ({
      id: e.id,
      role: e.role,
      who: e.role === "agent" ? state.name : "You",
      text: e.text,
      note: noteOf(e),
      // Saved entries come back from storage: keep only names.
      skills: namesIn(e.skills),
      files: namesIn(e.files),
      attachments: namesIn(e.attachments),
    })),
  };
}

const namesIn = (list) => (Array.isArray(list) ? list.filter((item) => typeof item === "string") : []);

function entryChip(doc, kind, text, title) {
  const chip = doc.createElement("span");
  chip.className = `entry-chip entry-${kind}`;
  chip.textContent = text;
  chip.title = title;
  return chip;
}

/**
 * What a turn carried, under the user's words: skills, then files, then
 * uploads by name. An upload has no path to point at — the bridge holds a
 * copy and deletes it when the session ends — so its own name is its title.
 */
function renderContextChips(doc, entry) {
  const list = doc.createElement("span");
  list.className = "entry-skills";
  for (const name of entry.skills) list.append(entryChip(doc, "skill", `$${name}`, name));
  for (const path of entry.files) list.append(entryChip(doc, "file", pathLabel(path), path));
  for (const name of entry.attachments) list.append(entryChip(doc, "upload", pathLabel(name), name));
  return list;
}

function renderEntry(doc, entry) {
  const item = doc.createElement("li");
  item.className = `entry entry-${entry.role}`;
  const who = doc.createElement("span");
  who.className = "who";
  who.textContent = entry.who;
  const text = doc.createElement("p");
  text.className = "entry-text";
  text.textContent = entry.text;
  item.append(who, text);
  if (entry.skills.length + entry.files.length + entry.attachments.length > 0) item.append(renderContextChips(doc, entry));
  if (entry.note !== null) {
    const note = doc.createElement("span");
    note.className = "entry-note";
    note.textContent = entry.note;
    item.append(note);
  }
  return item;
}

function setText(element, text) {
  element.hidden = text === null;
  element.textContent = text ?? "";
}

/**
 * Copy a view model into the page. Data attributes on the app root drive the
 * design's states in CSS. Verified manually in a browser.
 *
 * @param {object} vm From `viewModel`.
 * @param {Record<string, HTMLElement>} el Elements from `index.html`, by `data-role`.
 */
export function render(vm, el) {
  Object.assign(el.app.dataset, {
    mode: vm.mode,
    dim: String(vm.dim),
    dots: String(vm.dots),
    micMuted: String(vm.micMute.pressed),
    transcriptHidden: String(vm.transcript.hidden),
    sheetOpen: String(vm.transcript.sheetOpen),
  });
  el.connection.dataset.tone = vm.connection.tone;
  el["connection-text"].textContent = vm.connection.text;
  el.label.textContent = vm.label;
  el.hint.textContent = vm.hint;
  setText(el.caption, vm.caption);
  setText(el.error, vm.error === null ? null : vm.error.text);
  el["reply-card"].hidden = vm.replyCard === null;
  el["reply-card"].dataset.missed = String(vm.replyCard?.missed === true);
  setText(el["reply-card-text"], vm.replyCard?.text ?? null);
  el["reply-card-label"].textContent = vm.replyCard?.label ?? "";

  el.main.disabled = vm.main.disabled;
  el.main.dataset.action = vm.main.action;
  el["main-label"].textContent = vm.main.label;
  el["mic-mute"].setAttribute("aria-pressed", String(vm.micMute.pressed));
  el["mic-mute"].setAttribute("aria-label", vm.micMute.label);
  el.end.disabled = vm.end.disabled;

  el["volume-slider"].hidden = vm.volume.control !== "slider";
  if (el.volume.value !== String(vm.volume.value)) el.volume.value = String(vm.volume.value);
  el["voice-toggle"].hidden = vm.volume.control !== "toggle";
  el["voice-toggle"].setAttribute("aria-pressed", String(vm.volume.on));
  el["voice-label"].textContent = vm.volume.label;

  el["transcript-toggle"].setAttribute("aria-expanded", String(!vm.transcript.hidden));
  el["transcript-label"].textContent = vm.transcript.toggleLabel;
  el.sheet.setAttribute("aria-expanded", String(vm.transcript.sheetOpen));
  el.send.disabled = vm.send.disabled;

  const doc = el.transcript.ownerDocument;
  el.transcript.replaceChildren(...vm.entries.map((entry) => renderEntry(doc, entry)));
  el.transcript.scrollTop = el.transcript.scrollHeight;
}
