/**
 * Whether a stalled recording should make the panel start its audio afresh.
 *
 * After a reply has played, the iPhone's next recording can capture almost
 * nothing until the client is rebuilt (`docs/tech-debt.md`; the root cause is
 * unproved). The panel's answer is to reconnect, which works — the recording
 * after a reconnect is normal in every case the bridge log holds.
 *
 * It has to fire on **every** stall, not the first. The view used to compare
 * `state.error` by identity with what it last restarted for, and `MIC_STALLED`
 * (`web/core/errors.js`) is one shared object, so the second stall looked like
 * the one already handled. Bridge log, 2026-11-17 19:17: three stalls 17 s and
 * 33 s apart with no reconnect between them, then a normal recording as soon
 * as one happened.
 *
 * So the gate is held by the error *going away*, which it does when the next
 * turn starts, rather than by which object the error is.
 */

/** What the gate needs of `state.error`. */
export interface ErrorLike {
  code: string;
}

/** The stalled-recording error's code (`web/core/errors.js`, `MIC_STALLED`). */
export const MIC_STALLED_CODE = "mic_stalled";

/** Decides, once per stall, whether to restart the audio. */
export class RestartGate {
  private restarted = false;

  /**
   * Whether this draw should restart the audio.
   *
   * @param error The state's error, or null when there is none.
   * @returns True exactly once for each stall.
   */
  needed(error: ErrorLike | null): boolean {
    if (error?.code !== MIC_STALLED_CODE) {
      this.restarted = false;
      return false;
    }
    if (this.restarted) return false;
    this.restarted = true;
    return true;
  }
}
