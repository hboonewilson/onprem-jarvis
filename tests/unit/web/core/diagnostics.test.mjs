import assert from "node:assert/strict";
import { test } from "node:test";

import { shippingLog, toClientLog } from "../../../../web/core/diagnostics.js";

test("toClientLog_error_shipsWithoutTheWebPrefixAndWithTheTurnInTheEnvelope", () => {
  const frame = toClientLog("error", "web.player.playback.failed", { turn: "t-1", error: "NotAllowedError" });

  assert.deepEqual(frame, {
    turn: "t-1",
    payload: { event: "player.playback.failed", level: "error", fields: { error: "NotAllowedError" } },
  });
});

test("toClientLog_warn_isShipped", () => {
  assert.equal(toClientLog("warn", "web.mic.acquire.failed", { error: "NotAllowedError" }).payload.level, "warn");
});

test("toClientLog_milestones_shipAsInfo", () => {
  assert.equal(toClientLog("debug", "web.player.unlock.succeeded").payload.level, "info");
  assert.equal(toClientLog("info", "web.player.playback.started", { bytes: 3 }).payload.fields.bytes, 3);
  assert.equal(toClientLog("info", "web.app.recording.stop_tapped", { turn: "t-1" }).turn, "t-1");
});

test("toClientLog_replySegmentPlayback_shipsGapsAndTheEnd", () => {
  const waited = toClientLog("info", "web.player.segment.waited", { turn: "t-1", segment: 2, ms: 850 });
  assert.deepEqual(waited.payload.fields, { segment: 2, ms: 850 });
  const finished = toClientLog("info", "web.player.reply.finished", { turn: "t-1", segments: 3 });
  assert.deepEqual(finished.payload.fields, { segments: 3 });
});

test("toClientLog_micAndPageLifecycle_shipWithTheirFields", () => {
  const checked = toClientLog("info", "web.mic.track.checked", { state: "live", muted: true });
  assert.deepEqual(checked.payload.fields, { state: "live", muted: true });
  const stopped = toClientLog("info", "web.mic.recording.stopped", { ms: 5200, muted: false });
  assert.deepEqual(stopped.payload.fields, { ms: 5200, muted: false });
  assert.equal(toClientLog("info", "web.app.turn.started", { hides: 2 }).payload.fields.hides, 2);
  for (const event of ["web.mic.track.unmuted", "web.app.page.hidden", "web.app.page.shown", "web.app.page.restored"]) {
    assert.notEqual(toClientLog("info", event), null, event);
  }
});

test("toClientLog_userActions_shipByPrefixWithNoListEntry", () => {
  const tapped = toClientLog("info", "web.ui.main.tapped", { turn: "t-1", action: "send", disabled: false });
  assert.deepEqual(tapped, {
    turn: "t-1",
    payload: { event: "ui.main.tapped", level: "info", fields: { action: "send", disabled: false } },
  });
  // Names no one has written yet: the point of the prefix is that they ship anyway.
  assert.notEqual(toClientLog("info", "web.ui.whatever.tapped", {}), null);
  assert.notEqual(toClientLog("debug", "web.host.panel.mode", { mode: "tab" }), null);
});

test("toClientLog_bothEndsOfTheCaptureWindow_ship", () => {
  // The start was missing from MILESTONES while an ordering fault inside the
  // capture window was being hunted, which is why the prefix rule exists.
  assert.equal(toClientLog("info", "web.mic.recording.started", { mime: "audio/mp4" }).payload.fields.mime, "audio/mp4");
  assert.notEqual(toClientLog("info", "web.mic.recording.stopped", {}), null);
});

test("toClientLog_turnInterrupted_shipsBecauseItTouchesTheAudioSession", () => {
  assert.notEqual(toClientLog("info", "web.app.turn.interrupted", { turn: "t-1" }), null);
});

test("toClientLog_otherInfoAndDebug_stayLocal", () => {
  assert.equal(toClientLog("debug", "web.player.chunk.stale", {}), null);
  assert.equal(toClientLog("info", "web.app.history.reread", {}), null);
});

test("toClientLog_transportEvents_stayLocalSoADeadSocketCannotLoop", () => {
  assert.equal(toClientLog("warn", "web.transport.send.dropped", { type: "client.log" }), null);
});

test("toClientLog_userActionFieldsOutsideTheAllowlist_areLeftOut", () => {
  // A typed message's length ships; the message itself has no field to ride in.
  const fields = { chars: 12, text: "what time is it", path: "/vault/secret.md" };

  assert.deepEqual(toClientLog("info", "web.ui.text.sent", fields).payload.fields, { chars: 12 });
});

test("toClientLog_fieldsOutsideTheAllowlistOrUnsafe_areLeftOut", () => {
  const fields = { error: "x", reason: "free text", mime: "a\nb", bytes: 1.5, chunks: 2, final: true };

  assert.deepEqual(toClientLog("error", "web.player.playback.failed", fields).payload.fields, {
    error: "x",
    chunks: 2,
    final: true,
  });
});

test("toClientLog_noTurn_sendsNullTurn", () => {
  assert.equal(toClientLog("warn", "web.player.unlock.failed", { error: "x" }).turn, null);
});

test("toClientLog_eventNotInHouseStyle_staysLocal", () => {
  assert.equal(toClientLog("error", "web.Player-Failed", {}), null);
  assert.equal(toClientLog("error", "other.thing.failed", {}), null);
});

test("shippingLog_logsLocallyAlwaysAndShipsOnlyWhatToClientLogKeeps", () => {
  const local = [];
  const shipped = [];
  const log = shippingLog(
    (...args) => local.push(args),
    (frame) => shipped.push(frame),
  );

  log("info", "web.app.history.reread", {});
  log("error", "web.player.playback.failed", { error: "x" });

  assert.equal(local.length, 2);
  assert.equal(shipped.length, 1);
  assert.equal(shipped[0].payload.event, "player.playback.failed");
});

test("toClientLog_turnStarted_shipsHowManyFilesRodeAlong", () => {
  const frame = toClientLog("info", "web.app.turn.started", { turn: "t-1", mode: "text", skills: 0, files: 2 });

  assert.equal(frame.payload.fields.files, 2);
});
