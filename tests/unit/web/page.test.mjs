import assert from "node:assert/strict";
import { test } from "node:test";

import { ReturnReload, StaleReload, watchPage } from "../../../web/page.js";
import { recordingLog } from "./helpers.mjs";

function pageTargets() {
  const doc = new EventTarget();
  doc.visibilityState = "visible";
  return { doc, win: new EventTarget(), log: recordingLog() };
}

test("watchPage_hiddenThenShown_countsTheHideAndLogsBoth", () => {
  const { doc, win, log } = pageTargets();
  const page = watchPage(doc, win, log);

  doc.visibilityState = "hidden";
  doc.dispatchEvent(new Event("visibilitychange"));
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));

  assert.equal(page.hides, 1);
  assert.deepEqual(
    log.events.map((e) => e.event),
    ["web.app.page.hidden", "web.app.page.shown"],
  );
});

test("watchPage_restoredFromBackForwardCache_logsRestored", () => {
  const { doc, win, log } = pageTargets();
  watchPage(doc, win, log);

  const event = new Event("pageshow");
  event.persisted = true;
  win.dispatchEvent(event);
  win.dispatchEvent(new Event("pageshow"));

  assert.equal(log.named("web.app.page.restored").length, 1);
});

test("watchPage_returnFromHiddenOrBackForwardCache_callsOnReturn", () => {
  const { doc, win, log } = pageTargets();
  const returns = [];
  watchPage(doc, win, log, () => returns.push("returned"));

  doc.visibilityState = "hidden";
  doc.dispatchEvent(new Event("visibilitychange"));
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  const restored = new Event("pageshow");
  restored.persisted = true;
  win.dispatchEvent(restored);

  assert.equal(returns.length, 2);
});

function reloader() {
  const reloads = [];
  const log = recordingLog();
  return { reloader: new ReturnReload({ reload: () => reloads.push(1), log }), reloads, log };
}

test("returnReload_returnedWhileIdle_reloadsAtOnceAndLogsIt", () => {
  const { reloader: r, reloads, log } = reloader();

  r.returned({ turn: null });

  assert.equal(reloads.length, 1);
  assert.equal(log.named("web.app.page.reloading").length, 1);
});

test("returnReload_returnedMidTurn_waitsForTheTurnToEnd", () => {
  const { reloader: r, reloads } = reloader();

  r.returned({ turn: "t-1" });
  r.stateChanged({ turn: "t-1" });
  assert.equal(reloads.length, 0);
  r.stateChanged({ turn: null });

  assert.equal(reloads.length, 1);
});

test("returnReload_stateChangesWithoutAReturn_neverReload", () => {
  const { reloader: r, reloads } = reloader();

  r.stateChanged({ turn: null });

  assert.equal(reloads.length, 0);
});

// A cached bundle against a rebuilt bridge: the page is the only side that can
// act, because every frame the bridge sends fails its version guard.
test("stale_bridgeIsNewer_reloadsOnceToFetchTheMatchingBundle", () => {
  const log = recordingLog();
  let reloads = 0;
  const stale = new StaleReload({ reload: () => (reloads += 1), log, ourVersion: 10 });

  stale.peerSpeaks(11);
  stale.peerSpeaks(11);

  assert.equal(reloads, 1, "a second frame must not reload again");
  assert.equal(log.named("web.app.version.stale")[0].fields.peer_version, 11);
});

// Reloading would fetch this same bundle again, so it would loop forever.
test("stale_bridgeIsOlder_doesNotReload", () => {
  const log = recordingLog();
  let reloads = 0;
  const stale = new StaleReload({ reload: () => (reloads += 1), log, ourVersion: 10 });

  stale.peerSpeaks(9);

  assert.equal(reloads, 0);
  assert.equal(log.named("web.app.version.behind").length, 1);
});

test("stale_unreadableVersion_doesNotReload", () => {
  const log = recordingLog();
  let reloads = 0;
  const stale = new StaleReload({ reload: () => (reloads += 1), log, ourVersion: 10 });

  stale.peerSpeaks(undefined);

  assert.equal(reloads, 0);
});
