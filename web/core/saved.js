/**
 * The listener's settings, kept in the tab across reloads: volume, mic mute,
 * and the last reply this page heard.
 *
 * The page reloads itself on return from the background (`page.js`). The
 * transcript is not kept here: it lives on the bridge (`history.js`), so it
 * outlives the tab and reads the same on every device
 * (docs/plans/completed/plan-persistent-turns.md, slice 3). The heard reply
 * decides, after a reload, whether the reply card says it was missed.
 * `sessionStorage` keeps these for this tab until it closes; nothing leaves
 * the phone. Storage that is missing, blocked or full only means nothing is
 * kept: the page works as before.
 */

export const SAVED_KEY = "jarvis.page.v1";

/** Saves and restores the listener's settings. */
export class SavedPage {
  /**
   * @param {object} deps
   * @param {Storage|undefined} deps.storage `sessionStorage`, or undefined where blocked.
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   */
  constructor({ storage, log }) {
    Object.assign(this, { storage, log });
    this.last = { volume: null, micMuted: null, heardTurn: undefined };
    this.saveFailed = false;
  }

  /**
   * @returns {{volume: number|undefined, micMuted: boolean, heardTurn: string|null}|null}
   *   What was saved, or null. An unusable volume is undefined: the state keeps its own.
   */
  load() {
    let raw;
    try {
      raw = this.storage?.getItem(SAVED_KEY) ?? null;
      if (raw === null) return null;
      const value = JSON.parse(raw);
      // Saved before the volume control: voice mute was the only setting.
      const volume = Number.isFinite(value?.volume) ? value.volume : value?.muted === true ? 0 : undefined;
      const heardTurn = typeof value?.heardTurn === "string" ? value.heardTurn : null;
      return { volume, micMuted: value?.micMuted === true, heardTurn };
    } catch (error) {
      this.log("warn", "web.saved.load.failed", { error: error.name });
      return null;
    }
  }

  /** Save `state`'s volume, mic mute and heard reply, if any changed since the last save. */
  save({ volume, micMuted, heardTurn = null }) {
    if (this.storage === undefined) return;
    const last = this.last;
    if (volume === last.volume && micMuted === last.micMuted && heardTurn === last.heardTurn) return;
    this.last = { volume, micMuted, heardTurn };
    try {
      this.storage.setItem(SAVED_KEY, JSON.stringify({ volume, micMuted, heardTurn }));
    } catch (error) {
      if (!this.saveFailed) this.log("warn", "web.saved.save.failed", { error: error.name });
      this.saveFailed = true;
    }
  }
}
