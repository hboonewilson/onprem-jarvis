/**
 * Turn orchestration: user taps and server frames in, state changes and side
 * effects out. Tested with fakes; `client.js` builds it, and each shell wires
 * its controls to it.
 */

import { ATTACHMENT_CONTROLS } from "./attachment_controls.js";
import { CONTEXT_CONTROLS } from "./context_controls.js";
import { FILES_CONTROLS } from "./files_controls.js";
import { PAST_CONTROLS } from "./past_controls.js";
import { MIC_DEAD, MIC_STALLED, SEND_FAILED, VERSION_STALE } from "./errors.js";
import { MicError } from "./mic.js";
import { PLAYBACK_CONTROLS } from "./playback_controls.js";
import { initialState, reduce } from "./state.js";
import { mainAction } from "./voice.js";

/**
 * Stalls in a row before the listener is told to stop retrying.
 *
 * One stall is the transient iOS case, which a retry does clear. Three in a
 * row has only ever meant a host that cannot record at all.
 */
const MIC_DEAD_AFTER = 3;

/** Turns user taps and server frames into state changes and side effects. */
export class Controller {
  /**
   * @param {object} deps
   * @param {{send: Function, sendAudio: Function}} deps.transport
   * @param {Mic} deps.mic
   * @param {Player} deps.player
   * @param {() => string} deps.newTurnId
   * @param {{sessions: Function, turns: Function}} deps.history The history API (`history.js`).
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   * @param {(state: object) => void} deps.onState Called after every change.
   * @param {() => string} [deps.newRef] Supplies an attachment's own token;
   *   `newTurnId` by default, which is a UUID either way.
   */
  constructor({ transport, mic, player, newTurnId, page, history, log, onState, newRef }) {
    Object.assign(this, { transport, mic, player, newTurnId, page, history, log, onState });
    this.newRef = newRef ?? newTurnId;
    this.state = initialState();
    this.starting = false;
    this.stalls = 0;
    // Files offered but not yet stored, by their ref: held here rather than in
    // the state, which stays serialisable and free of host objects.
    this.pending = new Map();
    // The upload in flight for each ref, so `beforeUnload` and the tests can
    // tell whether one is still going.
    this.uploads = new Map();
    // A reply held while the host was in the background (`playback_controls.js`).
    this.heldTurn = null;
  }

  dispatch(action) {
    this.state = reduce(this.state, action);
    this.onState(this.state);
  }

  get canStartTurn() {
    const { connection, ready, turn, answered } = this.state;
    return connection === "open" && ready && (turn === null || answered) && !this.starting;
  }

  /**
   * The one main control. What it does follows the state (`mainAction` in
   * `voice.js`): talk, send, interrupt or play reply.
   */
  async tapMain() {
    const { action, disabled } = mainAction(this.state);
    // The resolved action and whether it was refused: the two facts that say
    // what the user meant by the tap (`web/core/README.md`, "User actions").
    this.log("info", "web.ui.main.tapped", { action, disabled, turn: this.state.turn });
    if (disabled) return;
    if (action === "replay") {
      this.replayReply();
      return;
    }
    if (action === "interrupt") this.interrupt();
    await this.tapMic();
  }

  /** Cut Jarvis off: abandon an in-flight turn, including buffered synthesis, and stop the voice. */
  interrupt() {
    const { turn } = this.state;
    if (turn !== null) {
      this.transport.send("turn.abort", {}, { turn });
      this.log("info", "web.app.turn.interrupted", { turn });
      this.dispatch({ type: "turn.aborted" });
    }
    this.player.stop();
    this.dispatch({ type: "playback.changed", speaking: false });
  }

  /** Tap to talk, tap again to send. */
  async tapMic() {
    if (this.state.recording) {
      // The send tap, and the last gesture before the reply, so the reply's
      // audio is unlocked here. Not on the tap that starts recording: iOS gives
      // an app one audio session, and inside a WKWebView the host app owns it,
      // so playing a moment of silence there can hand the recorder a live but
      // empty track (docs/plans/completed/plan-audio-session-contention.md).
      this.player.unlock(); // must run inside the tap, before any await
      // The send tap: where time to first audio starts (docs/plans/completed/plan-turn-latency-part-1.md).
      this.log("info", "web.app.recording.stop_tapped", { turn: this.state.turn });
      this.dispatch({ type: "recording.finished" });
      await this.mic.stop();
      return;
    }
    if (!this.canStartTurn) return;
    this.starting = true;
    try {
      await this.startVoiceTurn();
    } finally {
      this.starting = false;
    }
  }

  async startVoiceTurn() {
    try {
      await this.mic.acquire();
    } catch (error) {
      if (!(error instanceof MicError)) throw error;
      this.dispatch({ type: "error.raised", error: { code: error.code, message: error.message, retryable: true } });
      return;
    }
    const turn = this.beginTurn("voice");
    if (!this.transport.send("turn.begin", { mode: "voice", context: this.turnContext() }, { turn })) {
      await this.failToStart();
      return;
    }
    this.mic.record(({ seq, final, mime, bytes, stalled }) => {
      if (stalled) {
        this.abandonStalledRecording(turn);
        return;
      }
      // A recording that finished intact clears the run: the host can record.
      if (final) this.stalls = 0;
      this.transport.sendAudio({ turn, seq, final, mime }, bytes);
    });
  }

  /** Abort rather than send a stalled clip, which Whisper hears as "Thank you". */
  abandonStalledRecording(turn) {
    this.stalls += 1;
    this.transport.send("turn.abort", {}, { turn });
    this.log("warn", "web.app.recording.stalled", { turn, chunks: this.stalls });
    this.player.stop();
    this.dispatch({ type: "turn.aborted" });
    this.dispatch({ type: "error.raised", error: this.stalls >= MIC_DEAD_AFTER ? MIC_DEAD : MIC_STALLED });
  }

  /**
   * The bridge speaks another protocol version, so this bundle cannot talk to
   * it at all. Raised as an error the listener can read, because a shell that
   * cannot reload itself has nothing else to show.
   *
   * @param {number|undefined} peerVersion What the bridge said. Logged
   *   without fields: no allowlisted field name carries a protocol version,
   *   and the bridge records its own version on its side of the refusal.
   */
  bridgeSpeaksAnotherVersion(peerVersion) {
    this.log("warn", "web.app.version.stale", {});
    this.dispatch({ type: "error.raised", error: VERSION_STALE });
  }

  /** Start a typed turn. Blank text is ignored. */
  sendText(raw) {
    this.player.unlock(); // must run inside the tap, before any refusal
    const text = raw.trim();
    // How much was typed, never what: the text is the user's content.
    this.log("info", "web.ui.text.sent", { chars: text.length });
    if (text === "" || !this.canStartTurn) return;
    const turn = this.beginTurn("text", text);
    const context = this.turnContext();
    if (!this.transport.send("turn.begin", { mode: "text", text, context }, { turn })) void this.failToStart();
  }

  /** Abandon the in-flight turn, here and on the bridge. */
  async abort() {
    const { turn } = this.state;
    if (turn === null) return;
    this.transport.send("turn.abort", {}, { turn });
    this.log("info", "web.app.turn.aborted", { turn });
    await this.stopLocalWork();
    this.dispatch({ type: "turn.aborted" });
  }

  /** Apply what this tab saved before a reload: volume, mic mute, the reply heard. */
  restore({ volume, micMuted, heardTurn }) {
    this.dispatch({ type: "saved.restored", volume, micMuted, heardTurn });
    this.player.setVolume(this.state.volume);
    this.mic.setMuted(this.state.micMuted);
  }

  /** Mic mute is local to the recording; the socket is never touched. */
  toggleMicMute() {
    this.dispatch({ type: "mic.mute.toggled" });
    this.log("info", "web.ui.mic.mute.toggled", { app_muted: this.state.micMuted });
    this.mic.setMuted(this.state.micMuted);
  }

  /** @param {number|string} volume 0-100, e.g. a range input's value. */
  setVolume(volume) {
    this.dispatch({ type: "volume.changed", volume: Number(volume) });
    this.player.setVolume(this.state.volume);
  }

  /** Where volume can't be set (iOS): switch the voice off, or back on. */
  toggleVoice() {
    this.setVolume(this.state.volume > 0 ? 0 : 100);
    this.log("info", "web.ui.voice.toggled", { volume: this.state.volume });
  }

  toggleTranscript() {
    this.dispatch({ type: "transcript.toggled" });
  }

  toggleSheet() {
    this.dispatch({ type: "sheet.toggled" });
  }

  /**
   * End the session as the page sees it: stop whatever is in flight and clear
   * the transcript. The agent's conversation itself is not reset (the bridge
   * may not reset gateway sessions; docs/plans/completed/plan-ui-overhaul.md).
   */
  async endSession() {
    const { turn } = this.state;
    this.log("info", "web.ui.session.ended", { turn });
    // The bridge stops any turn in flight and moves to a fresh conversation.
    this.transport.send("session.new", {});
    this.log("info", "web.app.session.ended", { turn });
    await this.stopLocalWork();
    this.dispatch({ type: "session.ended" });
  }

  /** The assistant goes by its bridge's name, which the bridge wrote into the page. */
  useName(name) {
    this.dispatch({ type: "page.named", name });
  }

  /** This device ignores a page's volume (iOS): offer voice on/off instead. */
  useVolumeToggle() {
    this.dispatch({ type: "volume.control", control: "toggle" });
  }

  onConnection(status) {
    this.dispatch({ type: "connection.changed", status });
    if (status !== "open") {
      void this.stopLocalWork();
      // The ids were issued for a connection that is gone, so no upload in
      // flight can finish; a chip stuck at 60% is worse than one that says so.
      this.failUploadsInFlight();
    }
  }

  onServerMessage(message) {
    const before = this.state.turn;
    this.dispatch({ type: "server.message", message });
    if (before !== null && this.state.turn === null && this.mic.recording) void this.mic.cancel();
    if (message.type === "hello.ack" && message.payload.ready) {
      this.onBridgeReady();
      void this.loadCurrentHistory();
    }
    if (message.type === "files.delta") void this.onFilesDelta(message.payload);
    if (message.type === "attachment.accepted") this.onAttachmentAccepted(message.payload);
  }

  beginTurn(mode, text) {
    const turn = this.newTurnId();
    const { tray: skills, trayFiles: files } = this.state;
    const attachments = this.readyAttachmentIds();
    this.player.beginTurn(turn);
    this.dispatch({ type: "turn.started", turn, mode, text, skills, files, attachments });
    const counts = { skills: skills.length, files: files.length, attachments: attachments.length };
    this.log("info", "web.app.turn.started", { turn, mode, hides: this.page.hides, ...counts });
    return turn;
  }

  async failToStart() {
    const { turnSkills: skills, turnFiles: files } = this.state;
    await this.stopLocalWork();
    this.dispatch({ type: "turn.aborted" });
    this.dispatch({ type: "tray.restored", skills, files });
    this.dispatch({ type: "error.raised", error: SEND_FAILED });
  }

  async stopLocalWork() {
    this.player.stop();
    await this.mic.cancel();
  }
}

// The context tray's, the Files tab's, the history's and the reply audio's controls.
Object.assign(Controller.prototype, ATTACHMENT_CONTROLS, CONTEXT_CONTROLS, FILES_CONTROLS, PAST_CONTROLS, PLAYBACK_CONTROLS);
