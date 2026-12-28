// What the stub bridge says, as pure data: each input returns timed steps
// `{afterMs, turn, send}` or `{afterMs, turn, drop: true}`. The server only
// executes them, so the script is unit tested without a socket.
//
// Text commands for manual checks: "/drop" drops the socket mid-turn,
// "/error" fails the turn with a retryable error.

import { encodeAudioFrame, encodeControl } from "../../../../web/core/transport.js";

// Deliberately scrambled, with a duplicate and the final chunk before the end.
export const TTS_SEND_ORDER = [2, 0, 0, 3, 1];
const TTS_CHUNKS = 4;
/** What the stub's Files tab holds; its hash is checked only on deltas, which the stub never sends. */
export const STUB_FILES = {
  root: "/stub/vault",
  roots: ["/stub/repos", "/stub/vault"],
  epoch: "stub",
  version: 0,
  hash: "stub",
  entries: { notes: "dir", "notes/ideas.md": "file", "README.md": "file" },
};
/** What the stub's backend declares, as the real bridge's `AGENT_BACKEND` does. */
export const STUB_CAPABILITIES = { skills: true, files: true, attachments: true };
/** The stub's per-file limit, small enough that a test can exceed it on purpose. */
export const STUB_MAX_ATTACHMENT_BYTES = 64 * 1024;
/** The chunk size the stub asks for, small enough that a test sees more than one. */
export const STUB_CHUNK_BYTES = 4 * 1024;
/** What the stub lists in the Skills tab. */
export const STUB_SKILLS = [
  { name: "github", description: "(stub) Issues, pull requests and repos." },
  { name: "weather", description: "(stub) Current weather and forecasts." },
];

function splitBytes(bytes, parts) {
  const size = Math.ceil(bytes.length / parts);
  return Array.from({ length: parts }, (_, i) => bytes.subarray(i * size, (i + 1) * size));
}

export class StubScript {
  /**
   * @param {{ttsBytes: Uint8Array, stepMs?: number, vaultRoot?: string}} options
   *   ttsBytes: the reply audio, e.g. a real Ogg/Opus file.
   *   stepMs: pause between steps, so phases are visible in a browser.
   *   vaultRoot: named in `hello.ack`, as `BRIDGE_VAULT_ROOT` makes the bridge do.
   *   history: where finished turns are kept (`history.mjs`); none kept without it.
   *   capabilities: what the backend declares, named in `hello.ack`; both by default.
   */
  constructor({ ttsBytes, stepMs = 300, vaultRoot, history, capabilities = STUB_CAPABILITIES }) {
    this.ttsBytes = ttsBytes;
    this.stepMs = stepMs;
    this.vaultRoot = vaultRoot;
    this.capabilities = capabilities;
    this.history = history;
    this.activeTurn = null;
    this.voice = null;
    // Uploads in flight and stored, by the id this stub issued, as the real
    // bridge's `AttachmentStore` keeps them.
    this.uploads = new Map();
    this.nextUpload = 0;
  }

  /** Whether steps for `turn` should still be sent. */
  isActive(turn) {
    return turn === null || turn === this.activeTurn;
  }

  onControl(message) {
    const handlers = {
      hello: () => {
        const vault = this.vaultRoot ? { vault_root: this.vaultRoot } : {};
        const limit = this.capabilities.attachments ? { max_attachment_bytes: STUB_MAX_ATTACHMENT_BYTES } : {};
        const payload = { ready: true, ...vault, ...limit, capabilities: this.capabilities };
        return this.timeline(null, [this.control("hello.ack", payload)]);
      },
      "turn.begin": () => this.onBegin(message.turn, message.payload),
      "turn.abort": () => this.onAbort(message.turn),
      // A fresh conversation: drop the turn in flight and start a new session.
      "session.new": () => {
        this.history?.newSession();
        return this.activeTurn === null ? [] : this.onAbort(this.activeTurn);
      },
      // Diagnostics are for the real bridge log; the stub has no answer to give.
      "client.log": () => [],
    };
    // The real bridge registers these handlers only when its backend declares
    // them, so an undeclared one is refused rather than answered empty.
    if (this.capabilities.skills) {
      handlers["skills.list"] = () => this.timeline(null, [this.control("skills", { skills: STUB_SKILLS })]);
    }
    if (this.capabilities.files) {
      handlers["files.sync"] = () => this.timeline(null, [this.control("files.snapshot", STUB_FILES)]);
    }
    if (this.capabilities.attachments) {
      handlers["attachment.offer"] = () => this.onOffer(message.payload);
    }
    const handler = handlers[message.type];
    if (handler === undefined) {
      return this.timeline(null, [
        this.control("error", { code: "unsupported_type", message: `Stub does not handle '${message.type}'.` }),
      ]);
    }
    return handler();
  }

  /** Answer `attachment.offer`, as the real bridge does: on the declared size. */
  onOffer({ ref, name, bytes }) {
    if (bytes > STUB_MAX_ATTACHMENT_BYTES) {
      const message = `(stub) That file is ${bytes} bytes, over the stub's ${STUB_MAX_ATTACHMENT_BYTES} byte limit.`;
      return this.timeline(null, [this.control("attachment.refused", { ref, message })]);
    }
    this.nextUpload += 1;
    const id = `stubupload${String(this.nextUpload).padStart(4, "0")}`;
    this.uploads.set(id, { ref, name, bytes, got: 0, seq: 0 });
    return this.timeline(null, [
      this.control("attachment.accepted", { ref, id, chunk_bytes: STUB_CHUNK_BYTES }),
    ]);
  }

  /**
   * One chunk of an upload; the last is answered with `attachment.stored`.
   *
   * A chunk for an unknown or already-stored upload, or one out of sequence,
   * is dropped — the real bridge raises a `ProtocolError` for each of these
   * (`AttachmentStore.write`), and a stub that took them would let a browser
   * test pass on a sequence the bridge would refuse. Found exactly that way:
   * truncating an upload to one `final` chunk left this stub happily
   * accepting the rest.
   */
  onAttachment({ header, payload }) {
    const upload = this.uploads.get(header.id);
    if (upload === undefined || upload.stored || header.seq !== upload.seq) return [];
    upload.got += payload.length;
    upload.seq += 1;
    if (!header.final) return [];
    upload.stored = true;
    return this.timeline(null, [
      this.control("attachment.stored", { id: header.id, name: upload.name, bytes: upload.got }),
    ]);
  }

  /**
   * What each attachment id is called and how much of it arrived, for the
   * reply to name. The byte count is what makes a browser test able to prove
   * a multi-chunk upload arrived whole rather than merely finished.
   */
  /** The uploads named, as `TurnRecordPayload.attachments` carries them. */
  attachmentsOf(ids) {
    return ids.flatMap((id) => {
      const upload = this.uploads.get(id);
      return upload === undefined ? [] : [{ id, name: upload.name, bytes: upload.got }];
    });
  }

  attachmentLabels(ids) {
    return ids.map((id) => {
      const upload = this.uploads.get(id);
      return upload === undefined ? id : `${upload.name} (${upload.got} bytes)`;
    });
  }

  onAudio({ header, payload }) {
    if (this.voice === null || header.turn !== this.voice.turn) return [];
    this.voice.bytes += payload.length;
    this.voice.mime = header.mime ?? this.voice.mime;
    if (!header.final) return [];
    const { turn, bytes, mime, skills, files, attachments } = this.voice;
    this.voice = null;
    const heard = `(stub) heard ${bytes} bytes of ${mime ?? "an unreported type"}`;
    const reply = "I heard you. This is the stub bridge.";
    this.history?.record({ turn, heard, reply, skills, files, attachments });
    return this.timeline(turn, [
      this.control("status", { phase: "transcribing", label: "" }, turn),
      this.control("transcript", { text: heard }, turn),
      ...this.reply(turn, reply),
    ]);
  }

  onBegin(turn, { mode, text, context = {} }) {
    this.activeTurn = turn;
    const { skills = [], files = [] } = context;
    if (mode === "voice") {
      this.voice = { turn, bytes: 0, mime: undefined, skills, files, attachments: this.attachmentsOf(context.attachments ?? []) };
      return this.timeline(turn, [this.control("status", { phase: "receiving_audio", label: "" }, turn)]);
    }
    if (text === "/drop") {
      return this.timeline(turn, [...this.reply(turn, "This reply will be cut off").slice(0, 3), { drop: true }]);
    }
    if (text === "/error") {
      const error = { code: "stub_error", message: "The stub bridge failed this turn on purpose.", retryable: true };
      return this.timeline(turn, [this.control("status", { phase: "agent_running", label: "" }, turn), this.control("error", error, turn)]);
    }
    const attached = this.attachmentLabels(context.attachments ?? []);
    const withFiles = attached.length > 0 ? ` I have ${attached.join(", ")}.` : "";
    const reply = `You said: ${text}. This is the stub bridge.${withFiles}`;
    this.history?.record({ turn, heard: text, reply, skills, files, attachments: this.attachmentsOf(context.attachments ?? []) });
    return this.timeline(turn, this.reply(turn, reply));
  }

  onAbort(turn) {
    if (turn === this.activeTurn) this.activeTurn = null;
    return this.timeline(turn, [this.control("status", { phase: "idle", label: "" }, turn)], { force: true });
  }

  reply(turn, text) {
    const words = text.match(/\S+\s*/g);
    const tts = splitBytes(this.ttsBytes, TTS_CHUNKS);
    const last = TTS_CHUNKS - 1;
    return [
      this.control("status", { phase: "agent_running", label: "Thinking" }, turn),
      ...words.map((word) => this.control("reply.delta", { text: word }, turn)),
      this.control("reply.final", { text }, turn),
      this.control("status", { phase: "synthesizing", label: "" }, turn),
      // One reply segment: its caption (protocol v4), then its audio in
      // scrambled chunks, then the end frame (protocol v3).
      this.control("reply.segment", { segment: 0, text }, turn),
      ...TTS_SEND_ORDER.map((seq) => ({
        send: encodeAudioFrame({ turn, seq, final: false, segment: 0, segment_final: seq === last }, tts[seq]),
      })),
      { send: encodeAudioFrame({ turn, seq: TTS_CHUNKS, final: true }, new Uint8Array()) },
      this.control("status", { phase: "idle", label: "" }, turn),
    ];
  }

  control(type, payload, turn) {
    return { send: encodeControl(type, payload, { turn }) };
  }

  timeline(turn, steps, { force = false } = {}) {
    return steps.map((step, i) => ({ ...step, turn: force ? null : turn, afterMs: i * this.stepMs }));
  }
}
