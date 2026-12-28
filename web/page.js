/**
 * The page's own lifecycle: going to the background and coming back.
 *
 * On iOS, after the page was backgrounded, the mic captures ~0.5 s and then
 * stalls while its track still reports live, until the page is reloaded
 * (docs/tech-debt.md). So the page reloads itself on return, between turns.
 */

/**
 * Log the page going to the background and back, and count the hides, so a
 * turn can say whether the page was backgrounded since it loaded.
 *
 * @param {EventTarget & {visibilityState: string}} doc The document.
 * @param {EventTarget} win The window, for `pageshow`.
 * @param {(level: string, event: string, fields?: object) => void} log
 * @param {() => void} [onReturn] The page came back from the background.
 * @param {{hides: number}} [page] Where to count, if the caller already holds it.
 * @returns {{hides: number}} Live count of hides since load.
 */
export function watchPage(doc, win, log, onReturn = () => {}, page = { hides: 0 }) {
  doc.addEventListener("visibilitychange", () => {
    const hidden = doc.visibilityState === "hidden";
    if (hidden) page.hides += 1;
    log("info", hidden ? "web.app.page.hidden" : "web.app.page.shown", { hides: page.hides });
    if (!hidden && page.hides > 0) onReturn();
  });
  win.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    log("info", "web.app.page.restored", { hides: page.hides });
    onReturn();
  });
  return page;
}

/**
 * Reload the page once it is back from the background and no turn is in
 * flight. On iOS the mic captures ~0.5 s and then stalls after the page was
 * backgrounded, until a reload (docs/tech-debt.md).
 */
export class ReturnReload {
  /**
   * @param {object} deps
   * @param {() => void} deps.reload Reloads the page.
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   */
  constructor({ reload, log }) {
    Object.assign(this, { reload, log });
    this.pending = false;
  }

  /** The page came back; reload now if idle, else when the turn ends. */
  returned(state) {
    this.pending = true;
    this.stateChanged(state);
  }

  stateChanged(state) {
    if (!this.pending || state.turn !== null) return;
    this.pending = false;
    this.log("info", "web.app.page.reloading");
    this.reload();
  }
}

/**
 * Reload once when the bridge turns out to speak a newer protocol.
 *
 * A cached bundle and a rebuilt bridge cannot talk: every frame the bridge
 * sends fails this bundle's version guard, the error explaining that included,
 * so the page is the only side able to act. Observed 2026-10-19, when a cached
 * v8 page retried against a v10 bridge for 36 minutes in silence.
 *
 * Only a *newer* bridge reloads. If this page is the newer side the bridge
 * needs the pull, and reloading would fetch this same bundle in a loop.
 */
export class StaleReload {
  /**
   * @param {object} deps
   * @param {() => void} deps.reload Reloads the page.
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   * @param {number} deps.ourVersion The protocol version this bundle speaks.
   */
  constructor({ reload, log, ourVersion }) {
    Object.assign(this, { reload, log, ourVersion });
    this.reloaded = false;
  }

  /**
   * The bridge declared `peerVersion`. Reload if that means we are behind.
   *
   * @param {number|undefined} peerVersion Undefined if it was unreadable.
   */
  peerSpeaks(peerVersion) {
    if (typeof peerVersion !== "number" || this.reloaded) return;
    if (peerVersion <= this.ourVersion) {
      this.log("warn", "web.app.version.behind", { peer_version: peerVersion, ours: this.ourVersion });
      return;
    }
    this.reloaded = true;
    this.log("warn", "web.app.version.stale", { peer_version: peerVersion, ours: this.ourVersion });
    this.reload();
  }
}
