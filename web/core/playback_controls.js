/**
 * The reply audio's controls, mixed into `Controller`: what the player says
 * back, the reply card, and the host app going to the background. Each runs
 * with `this` as the controller.
 *
 * A reply that reaches a host in the background is held, not played: the web
 * page reloads itself on return, but a plug-in cannot reload its host, and a
 * reply that plays (or starts) unheard would otherwise count as heard. The
 * bridge keeps the reply's audio, so the reply card plays it on return.
 */

import { PLAYBACK_BLOCKED, SEND_FAILED, playbackFailed } from "./errors.js";

export const PLAYBACK_CONTROLS = {
  /** The player started speaking segment `segment` of the reply: caption it. */
  onSegment(segment) {
    this.dispatch({ type: "playback.segment", segment });
  },

  /** The player started or finished speaking a reply; a start means its turn was heard. */
  onSpeaking(speaking) {
    this.dispatch({ type: "playback.changed", speaking, turn: this.player.turn });
  },

  /**
   * The host app went to the background or came back. Hidden mid-reply, the
   * reply stops and the rest of its audio is held for the reply card.
   *
   * @param {boolean} visible
   */
  setHostVisible(visible) {
    const { speaking } = this.state;
    this.log("info", "web.host.visibility.changed", { visible });
    this.dispatch({ type: "host.visibility", visible });
    if (visible || !speaking) return;
    this.holdReply(this.player.turn);
    this.player.stop();
  },

  onAudio(header, payload) {
    if (this.state.hostHidden) this.holdReply(header.turn);
    if (header.turn === this.heldTurn) return;
    this.player.accept(header, payload);
  },

  /** Play none of `turn`'s audio from here on; the reply card can ask for it again. */
  holdReply(turn) {
    if (turn === null || turn === this.heldTurn) return;
    this.heldTurn = turn;
    this.log("info", "web.app.reply.held", { turn });
  },

  /**
   * The reply card: play the latest reply again, sent by the bridge, which
   * keeps its audio. Runs inside the tap, so the audio is unlocked first.
   */
  playLastReply() {
    this.player.unlock(); // must run inside the tap
    const turn = this.state.lastReply?.turn;
    this.log("info", "web.ui.reply.replayed", { turn: turn ?? null });
    if (turn === undefined) return;
    this.heldTurn = null;
    this.player.beginTurn(turn);
    this.log("info", "web.app.reply.replay_requested", { turn });
    if (!this.transport.send("reply.replay", {}, { turn })) {
      this.player.stop();
      this.dispatch({ type: "error.raised", error: SEND_FAILED });
    }
  },

  onPlaybackError(error) {
    const blocked = error.name === "NotAllowedError";
    this.dispatch({ type: "error.raised", error: blocked ? PLAYBACK_BLOCKED : playbackFailed(error.name) });
  },

  /** The Play reply button: play a reply the browser held back. Runs inside the tap. */
  replayReply() {
    if (this.player.replay()) this.dispatch({ type: "error.cleared" });
  },
};
