import assert from "node:assert/strict";
import { test } from "node:test";

import { SAVED_KEY, SavedPage } from "../../../../web/core/saved.js";
import { recordingLog } from "../helpers.mjs";

/** sessionStorage's interface over a Map; can be told to refuse writes. */
class FakeStorage {
  items = new Map();
  writes = 0;
  full = false;

  getItem(key) {
    return this.items.get(key) ?? null;
  }

  setItem(key, value) {
    this.writes += 1;
    if (this.full) throw new Error("QuotaExceededError");
    this.items.set(key, value);
  }
}

function saved(storage = new FakeStorage()) {
  const log = recordingLog();
  return { page: new SavedPage({ storage, log }), storage, log };
}

test("savedPage_saveThenLoad_returnsTheVolumeMicMuteAndHeardReply", () => {
  const { page } = saved();

  page.save({ volume: 40, micMuted: true, heardTurn: "t-1" });

  assert.deepEqual(page.load(), { volume: 40, micMuted: true, heardTurn: "t-1" });
});

test("savedPage_save_neverKeepsTheTranscript_whichLivesOnTheBridge", () => {
  const { page, storage } = saved();

  page.save({ entries: [{ id: "t-1:user", text: "private words" }], volume: 40, micMuted: false });

  assert.doesNotMatch(storage.items.get(SAVED_KEY), /private words/);
});

test("savedPage_load_fromBeforeTheVolumeControl_turnsVoiceMuteIntoVolumeZero", () => {
  const { page, storage } = saved();
  storage.items.set(SAVED_KEY, JSON.stringify({ entries: [], muted: true }));

  assert.deepEqual(page.load(), { volume: 0, micMuted: false, heardTurn: null });
});

test("savedPage_save_unchangedSettings_doesNotWriteAgain", () => {
  const { page, storage } = saved();
  const state = { entries: [], volume: 100, micMuted: false };

  page.save(state);
  page.save({ ...state, entries: [{}], phase: "agent_running" });

  assert.equal(storage.writes, 1);
});

test("savedPage_load_nothingSaved_returnsNull", () => {
  assert.equal(saved().page.load(), null);
});

test("savedPage_load_corruptValue_returnsNullAndWarns", () => {
  const { page, storage, log } = saved();
  storage.items.set(SAVED_KEY, "{not json");

  assert.equal(page.load(), null);
  assert.equal(log.named("web.saved.load.failed")[0].level, "warn");
});

test("savedPage_load_dropsValuesOfTheWrongKind", () => {
  const { page, storage } = saved();
  storage.items.set(SAVED_KEY, JSON.stringify({ volume: "loud", micMuted: "yes", heardTurn: 7 }));

  assert.deepEqual(page.load(), { volume: undefined, micMuted: false, heardTurn: null });
});

test("savedPage_save_storageFull_warnsOnceAndNeverThrows", () => {
  const { page, storage, log } = saved();
  storage.full = true;

  page.save({ volume: 100, micMuted: false });
  page.save({ volume: 90, micMuted: false });

  assert.equal(log.named("web.saved.save.failed").length, 1);
});

test("savedPage_noStorage_loadsNullAndSavesNothing", () => {
  const page = new SavedPage({ storage: undefined, log: recordingLog() });

  page.save({ volume: 100, micMuted: false });

  assert.equal(page.load(), null);
});

test("savedPage_save_aNewlyHeardReply_isWrittenEvenIfNothingElseChanged", () => {
  const { page, storage } = saved();
  page.save({ volume: 100, micMuted: false, heardTurn: null });

  page.save({ volume: 100, micMuted: false, heardTurn: "t-1" });

  assert.equal(storage.writes, 2);
  assert.equal(page.load().heardTurn, "t-1");
});
