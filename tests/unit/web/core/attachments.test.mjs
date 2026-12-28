// The tray's attachments: offered, sending, stored, refused, removed.
//
// The state is pure, so every case here is a dispatch and an assertion. What
// is not here is the actual file reading, which is the shell's (`main.js`,
// `view.ts`): the core takes a name, a size and a way to read chunks.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  MAX_TRAY_ATTACHMENTS,
  attachmentProblem,
  initialAttachments,
} from "../../../../web/core/attachments.js";
import { initialState, reduce } from "../../../../web/core/state.js";

const ID = "abc123XYZ";

function after(...actions) {
  return actions.reduce((state, action) => reduce(state, action), initialState());
}

const offered = (ref = "r1", name = "notes.md", bytes = 7) => ({
  type: "attachment.offered",
  ref,
  name,
  bytes,
});
const accepted = (ref = "r1", id = ID) => ({
  type: "server.message",
  message: { type: "attachment.accepted", turn: null, payload: { ref, id, chunk_bytes: 262144 } },
});
const stored = (id = ID, name = "notes.md", bytes = 7) => ({
  type: "server.message",
  message: { type: "attachment.stored", turn: null, payload: { id, name, bytes } },
});
const refused = (ref = "r1", message = "That file is too large.") => ({
  type: "server.message",
  message: { type: "attachment.refused", turn: null, payload: { ref, message } },
});

test("initialAttachments_beforeAnything_isEmpty", () => {
  assert.deepEqual(initialAttachments().attachments, []);
  assert.deepEqual(initialAttachments().turnAttachments, []);
});

test("offered_aFile_showsAChipThatIsNotReadyYet", () => {
  const state = after(offered());

  assert.deepEqual(state.attachments, [
    { ref: "r1", id: null, name: "notes.md", bytes: 7, status: "offering", sent: 0 },
  ]);
});

test("accepted_anOffer_startsSendingUnderTheBridgesId", () => {
  const state = after(offered(), accepted());

  assert.equal(state.attachments[0].status, "sending");
  assert.equal(state.attachments[0].id, ID);
});

test("accepted_aRefTheTrayDoesNotHold_changesNothing", () => {
  // A stale frame for an upload the user already removed.
  const state = after(offered(), accepted("r9", "other1234"));

  assert.equal(state.attachments[0].status, "offering");
  assert.equal(state.attachments.length, 1);
});

test("progress_whileSending_countsWhatHasGone", () => {
  const state = after(offered("r1", "big.bin", 100), accepted(), {
    type: "attachment.progress",
    ref: "r1",
    sent: 40,
  });

  assert.equal(state.attachments[0].sent, 40);
});

test("stored_anUpload_isReadyUnderTheNameTheBridgeChose", () => {
  const state = after(offered("r1", "../../etc/passwd", 7), accepted(), stored(ID, "passwd", 7));

  assert.deepEqual(state.attachments, [
    { ref: "r1", id: ID, name: "passwd", bytes: 7, status: "stored", sent: 7 },
  ]);
});

test("refused_anUpload_saysSoOnThatChipAndNoOther", () => {
  const state = after(offered("r1"), offered("r2", "other.md", 3), refused("r1", "Too large."));

  assert.deepEqual(
    state.attachments.map((a) => [a.ref, a.status, a.problem]),
    [
      ["r1", "failed", "Too large."],
      ["r2", "offering", undefined],
    ],
  );
});

test("failed_locally_saysSoWithoutAskingTheBridge", () => {
  // A connection that dropped mid-upload: nothing will ever answer.
  const state = after(offered(), { type: "attachment.failed", ref: "r1", problem: "Lost the connection." });

  assert.equal(state.attachments[0].status, "failed");
  assert.equal(state.attachments[0].problem, "Lost the connection.");
});

test("removed_anUpload_takesItOutOfTheTray", () => {
  const state = after(offered("r1"), offered("r2", "b.md", 1), { type: "attachment.removed", ref: "r1" });

  assert.deepEqual(
    state.attachments.map((a) => a.ref),
    ["r2"],
  );
});

test("turnBegun_theTray_carriesOnlyTheStoredOnes", () => {
  // An upload still going cannot be in a turn: the bridge would refuse the
  // id, and the turn would end with "still arriving".
  const state = after(
    offered("r1"),
    accepted(),
    stored(),
    offered("r2", "half.bin", 100),
    accepted("r2", "def456XYZ"),
    { type: "turn.started", turn: "t-1", mode: "text", text: "what is in this?", attachments: [ID] },
  );

  assert.deepEqual(state.turnAttachments, [{ id: ID, name: "notes.md" }]);
  assert.deepEqual(state.attachments, [], "the tray empties with the turn");
});

test("sessionEnded_theTray_dropsEverything", () => {
  // The bridge deletes the files, so a chip for one would be a lie.
  const state = after(offered(), accepted(), stored(), { type: "session.ended" });

  assert.deepEqual(state.attachments, []);
});

test("attachmentProblem_aFileThatFits_isNone", () => {
  assert.equal(attachmentProblem({ name: "a.md", size: 10 }, [], { maxBytes: 100 }), null);
});

test("attachmentProblem_aFileOverTheLimit_saysSoWithoutAskingTheBridge", () => {
  // Refusing locally saves a round trip and names the file the user picked.
  const problem = attachmentProblem({ name: "big.mov", size: 200 }, [], { maxBytes: 100 });

  assert.match(problem, /big\.mov/);
  assert.match(problem, /too large/i);
});

test("attachmentProblem_aFullTray_saysSo", () => {
  const full = Array.from({ length: MAX_TRAY_ATTACHMENTS }, (_, n) => ({ ref: `r${n}` }));

  assert.match(attachmentProblem({ name: "a.md", size: 1 }, full, { maxBytes: 100 }), /10 files/);
});

test("attachmentProblem_anEmptyFile_isAllowed", () => {
  // An empty file is a file; the store takes it.
  assert.equal(attachmentProblem({ name: "empty.txt", size: 0 }, [], { maxBytes: 100 }), null);
});

test("attachmentProblem_aFolderDraggedIn_saysSo", () => {
  // A directory entry arrives with size 0 and no type; dropping one is a
  // mistake worth naming rather than uploading as an empty file.
  const problem = attachmentProblem({ name: "notes", size: 0, directory: true }, [], { maxBytes: 100 });

  assert.match(problem, /folder/i);
});

test("trayCleared_withUploads_takesThemToo", () => {
  // Clear is the one button that empties the tray; leaving a chip behind
  // would leave a file attached with no way to see it.
  const state = after(offered(), accepted(), stored(), { type: "tray.cleared" });

  assert.deepEqual(state.attachments, []);
});

test("textTurnSent_theUserEntry_namesWhatWasAttached", () => {
  // The tray chip goes with the message, so the entry is the only thing left
  // that says what the turn carried. A reference and a skill both leave one.
  const state = after(
    offered("r1", "Post_chiefs_run.gpx", 9),
    accepted(),
    stored(ID, "Post_chiefs_run.gpx", 9),
    { type: "turn.started", turn: "t-1", mode: "text", text: "what is this?", attachments: [ID] },
  );

  const entry = state.entries.find((e) => e.role === "user");
  assert.deepEqual(entry.attachments, ["Post_chiefs_run.gpx"]);
});

test("voiceTurnHeard_theUserEntry_namesWhatWasAttached", () => {
  // A voice turn's entry appears only when the bridge reports the words, by
  // which time the tray is long empty: the names must have been kept.
  const state = after(
    offered("r1", "clip.m4a", 9),
    accepted(),
    stored(ID, "clip.m4a", 9),
    { type: "turn.started", turn: "t-1", mode: "voice", attachments: [ID] },
    { type: "server.message", message: { type: "transcript", turn: "t-1", payload: { text: "what is this?" } } },
  );

  const entry = state.entries.find((e) => e.role === "user");
  assert.deepEqual(entry.attachments, ["clip.m4a"]);
});

test("turnAdoptedOnReconnect_theUserEntry_namesWhatWasAttached", () => {
  // A page that joins mid-turn never saw the tray. The bridge sends the
  // names for exactly this (`TurnRecordPayload.attachments`).
  const state = after({
    type: "server.message",
    message: {
      type: "hello.ack",
      turn: null,
      payload: {
        session: "s-1",
        ready: true,
        turn: {
          turn: "t-1",
          phase: "agent_running",
          label: "",
          heard: "what is this?",
          context: { skills: [], files: [], attachments: [ID] },
          attachments: [{ id: ID, name: "Post_chiefs_run.gpx", bytes: 9 }],
        },
      },
    },
  });

  const entry = state.entries.find((e) => e.role === "user");
  assert.deepEqual(entry.attachments, ["Post_chiefs_run.gpx"]);
});
