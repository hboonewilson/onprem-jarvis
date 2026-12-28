/**
 * What the Jarvis panel shows, from the core's state: a pure function, so the
 * tests can draw every screen without Obsidian (test/panel.test.ts). The view
 * (`view.ts`) only puts this on the page and wires the taps.
 */

import { mainAction, voicePhase, type Entry, type MainActionName, type State, type VoicePhase } from "jarvis-core";
import { pastViewModel, type PastItem } from "jarvis-past-view";

import { fileName } from "./attach";
import { replyCard, type ReplyCard } from "./reply_card";

/** The main control's words, as on the page (`web/views.js`). */
const MAIN_LABELS: Record<MainActionName, string> = {
  talk: "Start talking",
  send: "Done talking",
  replay: "Play reply",
  interrupt: "Interrupt",
};

/** What the status line says in each phase, as on the page. */
const PHASE_WORDS: Record<VoicePhase, string> = {
  offline: "Offline",
  starting: "Connecting…",
  listening: "Listening",
  reply_blocked: "Reply ready: tap Play reply",
  speaking: "Speaking",
  preparing: "Preparing voice…",
  thinking: "Thinking…",
  muted: "Mic muted",
  missed: "Reply ready: it came in while you were away",
  ready: "Ready",
};

/** The bridge's label while the agent runs a tool (`onprem_jarvis.bridge.turn.TOOLS_LABEL`). */
const TOOLS_LABEL = "Using tools…";
const THINKING_HINTS: Record<string, string> = {
  receiving_audio: "Sending…",
  transcribing: "Transcribing…",
  agent_running: "Working on a reply",
};

/** Under the status: what to do now, or what is happening (`web/views.js`, `PHASE_VIEWS`). */
function hintOf(state: State, phase: VoicePhase): string {
  switch (phase) {
    case "offline":
      return state.connection === "closed" ? "Can't reach the bridge. Check Settings → Jarvis." : "Connection lost, reconnecting…";
    case "starting":
      return `${state.name} is getting ready…`;
    case "listening":
      return state.micMuted ? "Your mic is muted" : "Go ahead, I'm listening";
    case "thinking":
      return state.label === TOOLS_LABEL ? TOOLS_LABEL : (THINKING_HINTS[state.phase] ?? THINKING_HINTS.agent_running);
    case "speaking":
      return "Tap Interrupt to stop";
    case "muted":
      return "Your mic is muted: unmute to talk";
    case "ready":
      return "Tap Start talking, or type a message";
    default:
      return "";
  }
}

/** The core's errors in this host's words: Obsidian has no page to reload. */
const ERROR_WORDS: Record<string, string> = {
  mic_stalled: "The microphone picked up nothing, so Jarvis restarted its audio. Tap Start talking and try again.",
  // Obsidian's iOS webview handed us a live but silent track for an entire
  // afternoon on 2026-11-29 while Safari on the same phone recorded normally,
  // and no reload, force-quit or reinstall changed it. That particular cause
  // was ours and is fixed (docs/design/design-ios-audio-session.md), but a
  // host that delivers nothing several times running is still a host this
  // app cannot record on, so send the listener somewhere that works rather
  // than ask for a fourth attempt.
  mic_dead:
    "Obsidian has given Jarvis no microphone audio several times. This is Obsidian's recording, not Jarvis: open the Jarvis page in a browser to use your voice.",
  // The page reloads itself into the matching bundle. This plug-in cannot:
  // its copy came from BRAT and only BRAT can replace it, so say that
  // instead of the core's "update it to carry on".
  version_stale:
    "This Jarvis plug-in is older than the bridge it is talking to. Update Jarvis in BRAT, then reopen this panel.",
};

export interface Panel {
  /** Above the conversation: what it shows, and its two buttons. */
  header: { title: string; pastLabel: string; newDisabled: boolean };
  status: string;
  /** Under the status: what to do now, or what is happening; empty for nothing. */
  hint: string;
  /** The sentence being spoken; empty when nothing is. */
  caption: string;
  /** The mic-mute and voice on/off toggles. */
  controls: { micMuted: boolean; voiceOn: boolean };
  main: { label: string; disabled: boolean; recording: boolean };
  /** Empty when there is none. */
  error: string;
  card: ReplyCard | null;
  /** The tray: skills, then notes. */
  chips: Chip[];
  /** The chips went with the turn just begun: shown, not removable. */
  trayLocked: boolean;
  /** Whether to offer the paperclip. */
  attach: boolean;
  /**
   * Newest turn first, each question above its reply: the text box is at the
   * top. `files` and `skills`: what went with that turn; absent when none.
   * `note`: "interrupted" or "typing…".
   */
  entries: {
    role: "user" | "agent";
    text: string;
    note?: string;
    skills?: string[];
    files?: FileChip[];
    /** Uploads sent with the turn: a name and no path, because the bridge holds the copy. */
    attachments?: { name: string }[];
  }[];
  /** Past sessions, in place of the conversation; null when it shows the current one. */
  past: {
    /** Loading, failed or empty; empty when there is nothing to say. */
    note: string;
    sessions: PastItem[];
    /** The past session being read, whose entries are `entries`. */
    reading: { title: string; when: string } | null;
  } | null;
}

export interface FileChip {
  name: string;
  path: string;
}

/**
 * A tray chip: `key` takes it out (a path, a skill's name, or an upload's own
 * ref) and is its tooltip.
 *
 * An upload also carries how it is going. A referenced note and an uploaded
 * one are otherwise the same name on the same chip while behaving
 * differently: the agent reads a reference live and can write back to it, and
 * sees only a copy of an upload.
 */
export interface Chip {
  kind: "skill" | "file" | "upload";
  name: string;
  key: string;
  /** Uploads only: "offering", "sending", "stored" or "failed". */
  status?: string;
  /** Uploads only: how much has gone, 0-100. */
  percent?: number;
}

const chip = (path: string): FileChip => ({ name: fileName(path), path });
const skillName = (name: string) => `$${name}`;

/** One upload's chip: its name, and how far it has got. */
function uploadChip(upload: State["attachments"][number]): Chip {
  const { ref, name, bytes, sent, status } = upload;
  return {
    kind: "upload",
    name: fileName(name),
    key: ref,
    status,
    percent: status === "stored" ? 100 : bytes > 0 ? Math.floor((sent / bytes) * 100) : 0,
  };
}

const trayChips = (
  skills: readonly string[],
  files: readonly string[],
  uploads: readonly State["attachments"][number][] = [],
): Chip[] => [
  ...skills.map((name) => ({ kind: "skill" as const, name: skillName(name), key: name })),
  ...files.map((path) => ({ kind: "file" as const, name: fileName(path), key: path })),
  ...uploads.map(uploadChip),
];

/** `entries` with the newest turn first, each turn's own order kept. */
function newestTurnFirst<T extends { turn: string }>(entries: readonly T[]): T[] {
  const turns: T[][] = [];
  for (const entry of entries) {
    const last = turns.at(-1);
    if (last && last[0].turn === entry.turn) last.push(entry);
    else turns.push([entry]);
  }
  return turns.reverse().flat();
}

/**
 * A voice turn empties the tray as the mic opens, but its question shows only
 * once the bridge hears it: until then the tray keeps what went with it
 * (`web/context_view.js`, `locked`).
 */
function trayLocked(state: State): boolean {
  const picked = state.tray.length + state.trayFiles.length + state.attachments.length > 0;
  const went = state.turnSkills.length + state.turnFiles.length + state.turnAttachments.length > 0;
  if (state.turn === null || picked || !went) return false;
  return !state.entries.some((e) => e.turn === state.turn && e.role === "user");
}

const entriesOf = (entries: readonly Entry[]): Panel["entries"] =>
  newestTurnFirst(entries).map((e) => ({
    role: e.role,
    text: e.text || (e.pending ? "…" : ""),
    ...(e.interrupted ? { note: "interrupted" } : e.pending ? { note: "typing…" } : {}),
    ...(e.skills ? { skills: e.skills.map(skillName) } : {}),
    ...(e.files ? { files: e.files.map(chip) } : {}),
    ...(e.attachments ? { attachments: e.attachments.map((name) => ({ name: fileName(name) })) } : {}),
  }));

/**
 * The panel for `state`.
 *
 * @param state From the core.
 * @param now For the past sessions' day headings.
 */
export function panel(state: State, now = new Date()): Panel {
  const main = mainAction(state);
  const locked = trayLocked(state);
  const past = pastViewModel(state, now);
  const phase = voicePhase(state);
  const spoken = state.speaking && state.playingSegment !== null ? state.captions.texts[state.playingSegment] : undefined;
  return {
    header: { title: past.title, pastLabel: past.toggleLabel, newDisabled: !(state.ready && state.connection === "open") },
    status: `${state.name}: ${PHASE_WORDS[phase]}`,
    hint: hintOf(state, phase),
    caption: spoken ?? "",
    controls: { micMuted: state.micMuted, voiceOn: state.volume > 0 },
    main: { label: MAIN_LABELS[main.action], disabled: main.disabled, recording: state.recording },
    error: state.error ? (ERROR_WORDS[state.error.code] ?? state.error.message) : "",
    card: replyCard(state),
    chips: locked
      ? trayChips(state.turnSkills, state.turnFiles)
      : trayChips(state.tray, state.trayFiles, state.attachments),
    trayLocked: locked,
    // The paperclip: only where the bridge holds a store, and not while the
    // tray belongs to a turn in flight, where a file added now would be lost.
    attach: state.capabilities.attachments && !locked,
    entries: past.open ? entriesOf(past.entries ?? []) : entriesOf(state.entries),
    past: past.open ? { note: past.note ?? "", sessions: past.list ?? [], reading: past.banner } : null,
  };
}
