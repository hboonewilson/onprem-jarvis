/**
 * Types for the parts of the shared client core (`web/core/index.js`, plain
 * JS with JSDoc) this plug-in uses. The core's README is the reference; widen
 * these as the plug-in uses more of it. esbuild resolves `jarvis-core` to the
 * real module.
 */

declare module "jarvis-core" {
  export type VoicePhase =
    | "offline"
    | "starting"
    | "listening"
    | "reply_blocked"
    | "speaking"
    | "preparing"
    | "thinking"
    | "muted"
    | "missed"
    | "ready";

  export type MainActionName = "talk" | "send" | "interrupt" | "replay";

  export interface Entry {
    id: string;
    turn: string;
    role: "user" | "agent";
    text: string;
    pending: boolean;
    interrupted: boolean;
    /** Paths sent with this turn (user entries only); absent when none. */
    files?: readonly string[];
    /** Skills sent with this turn (user entries only); absent when none. */
    skills?: readonly string[];
    /** Names of uploads sent with this turn (user entries only); absent when none. */
    attachments?: readonly string[];
  }

  export interface Skill {
    name: string;
    description: string;
  }

  export interface ClientError {
    code: string;
    message: string;
    retryable: boolean;
  }

  /** The reducer's state; read only. */
  export interface State {
    connection: "connecting" | "open" | "reconnecting" | "closed";
    ready: boolean;
    turn: string | null;
    answered: boolean;
    label: string | null;
    recording: boolean;
    speaking: boolean;
    entries: readonly Entry[];
    error: ClientError | null;
    name: string;
    /** The latest reply whose audio the bridge keeps. */
    lastReply: { turn: string } | null;
    /** The host app is in the background. */
    hostHidden: boolean;
    /** The vault's folder on the agent's machine, from `hello.ack`; null without one. */
    vaultRoot: string | null;
    /** Absolute paths picked for the next turn. */
    trayFiles: readonly string[];
    /** The tray as it went with the current turn. */
    turnFiles: readonly string[];
    /** Uploads in the tray: copies the bridge holds, not paths. */
    attachments: readonly TrayUpload[];
    /** The upload ids that went with the current turn. */
    turnAttachments: readonly { id: string; name: string }[];
    /** The bridge's per-file attachment limit, from `hello.ack`. */
    attachmentLimit: number;
    /** What the backend and bridge declare, from `hello.ack`. */
    capabilities: { skills: boolean; files: boolean; attachments: boolean };
    /** The agent's skills, as the bridge last listed them. */
    skills: { status: "idle" | "loading" | "ready" | "failed"; items: readonly Skill[] };
    /** Skill names picked for the next turn, and as they went with the current one. */
    tray: readonly string[];
    turnSkills: readonly string[];
    /** The bridge's phase for the current turn (`receiving_audio`, `agent_running`…). */
    phase: string;
    micMuted: boolean;
    /** Reply volume, 0-100; 0 is the voice off. */
    volume: number;
    /** Each spoken segment's text, for captions. */
    captions: { turn: string | null; texts: readonly string[] };
    playingSegment: number | null;
    /** The agent session new turns go to, from the history. */
    currentSession: string | null;
    /** The past-sessions view (`web/core/past_state.js`). */
    past: {
      open: boolean;
      status: "idle" | "loading" | "ready" | "failed";
      sessions: readonly unknown[];
      viewing: { key: string; status: "loading" | "ready" | "failed"; entries: readonly Entry[] } | null;
    };
  }

  /** A minimal `Storage`. */
  export interface PlatformStorage {
    getItem(key: string): string | null;
    setItem(key: string, value: string): void;
  }

  export interface FetchResult {
    ok: boolean;
    status: number;
    json(): Promise<unknown>;
  }

  /** The host's APIs, as `browserPlatform` builds them. */
  export interface Platform {
    createSocket(url: string): WebSocket;
    setTimer(fn: () => void, ms: number): unknown;
    clearTimer(id: unknown): void;
    now(): number;
    fetch(url: string, init?: { cache?: string; credentials?: string }): Promise<FetchResult>;
    getUserMedia?(constraints: MediaStreamConstraints): Promise<MediaStream>;
    createRecorder(stream: MediaStream): MediaRecorder;
    createAudio(url?: string): HTMLAudioElement;
    createObjectURL(blob: Blob): string;
    revokeObjectURL(url: string): void;
    randomUUID(): string;
    storage?: PlatformStorage;
    console: Pick<Console, "debug" | "info" | "warn" | "error">;
  }

  export interface Controller {
    readonly state: State;
    tapMain(): void;
    /** The reply card. Call inside the tap. */
    playLastReply(): void;
    /** The host app went to the background (false) or came back (true). */
    setHostVisible(visible: boolean): void;
    sendText(text: string): void;
    /** Put an absolute path in the tray for the next turn, or take it out. */
    toggleFile(path: string): void;
    removeFile(path: string): void;
    /**
     * Offer a file for the next turn: a copy the bridge holds, as against a
     * path the agent already has. Nothing is read until the bridge answers.
     */
    attachFile(file: CoreFile): Promise<void>;
    /** Take an upload out of the tray, by the `ref` this client gave it. */
    removeAttachment(ref: string): void;
    interrupt(): void;
    /** Stop anything in flight; the bridge moves the agent to a fresh conversation. */
    endSession(): void;
    /** Open the past-sessions list, go back to it from one, or close it. */
    togglePast(): void;
    /** Read one past session; the current one closes the list. */
    viewSession(key: string): void;
    toggleMicMute(): void;
    /** The voice off (volume 0), or back on. */
    toggleVoice(): void;
    /** Ask the bridge for the agent's skills again. */
    requestSkills(): void;
    /** Put a skill in the tray for the next turn, or take it out. */
    toggleSkill(name: string): void;
    removeSkill(name: string): void;
  }

  export interface Client {
    controller: Controller;
    /**
     * The core's log (`web/core/client.js`): a JSON line on the console, and
     * the frame the bridge gets for a shipped event. The one path a shell
     * logs through; the plug-in's host events go through `HostLog`
     * (`host_log.ts`), which buffers until this can carry them.
     */
    log(level: string, event: string, fields?: Record<string, string | number | boolean>): void;
    start(): void;
    close(): void;
  }

  export interface ClientOptions {
    bridgeUrl: string;
    platform: Platform;
    onState: (state: State) => void;
    name?: string;
    page?: { hides: number };
  }

  /** A file as the core reads it: no host API, so each shell adapts its own. */
  export interface CoreFile {
    name: string;
    size: number;
    /** A folder dragged in, which the core refuses by name. */
    directory?: boolean;
    slice: (from: number, to: number) => { bytes: () => Promise<Uint8Array> };
  }

  /** One upload in the tray, offered, sending, stored or failed. */
  export interface TrayUpload {
    /** This client's own token for it; the key that takes it out again. */
    ref: string;
    /** The bridge's id, once it has issued one. */
    id: string | null;
    name: string;
    bytes: number;
    status: "offering" | "sending" | "stored" | "failed";
    sent: number;
    /** Why it will not arrive, when `status` is "failed". */
    problem?: string;
  }

  /** The bridge takes at most this many files in one turn. */
  export const MAX_TRAY_FILES: number;
  /** Uploads one turn may carry. */
  export const MAX_TRAY_ATTACHMENTS: number;
  /** OpenClaw resolves at most this many skills in one message. */
  export const MAX_TRAY_SKILLS: number;
  export function createClient(options: ClientOptions): Client;
  export function browserPlatform(win: Window): Platform;
  export function voicePhase(state: State): VoicePhase;
  export function mainAction(state: State): { action: MainActionName; disabled: boolean };
  /** The agent's path for a vault-relative one; null without a vault, or if it could leave it. */
  export function vaultPath(vaultRoot: string | null, relative: string, options?: { folder?: boolean }): string | null;
  /** The latest reply, if it can be played again now; `missed` if never heard. */
  export function replayableReply(state: State): { turn: string; missed: boolean } | null;

  /** How tall the text box may grow before it scrolls instead. */
  export const MAX_COMPOSER_ROWS: number;
  /** The height to set on the text box, and whether it must scroll. */
  export function autoGrow(measured: {
    contentHeight: number;
    lineHeight: number;
    extra: number;
    maxRows?: number;
  }): { height: number; scroll: boolean };
  /** What an `Enter` press means: `ignore` means an IME owns the key. */
  export function sendKey(
    event: Pick<KeyboardEvent, "key" | "shiftKey" | "altKey" | "ctrlKey" | "metaKey" | "isComposing" | "keyCode">,
    keyboard: { touch: boolean },
  ): "send" | "newline" | "ignore";
  /** True where the keyboard is an on-screen one, which has no Shift. */
  export function touchKeyboard(win: Window): boolean;
}
