// Attaching a file: the controller's side. The state is pure
// (`attachments.test.mjs`); what is tested here is the sequence it drives —
// offer, wait for the id, chunk the bytes, and report progress — and what it
// does when the answer never comes.

import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_TRAY_ATTACHMENTS } from "../../../../web/core/attachments.js";
import { appRig } from "./controller_rig.mjs";

const ID = "abc123XYZ";

/** A file the shell hands in: a name, a size, and a way to read a slice. */
function fakeFile(name, bytes) {
  return {
    name,
    size: bytes.length,
    slice: (from, to) => ({ bytes: () => Promise.resolve(bytes.slice(from, to)) }),
  };
}

const CAPABLE = { skills: true, files: true, attachments: true };

/** A connected controller whose bridge declared an attachment store. */
function rigWithStore({ capabilities = CAPABLE, maxBytes = 1024 } = {}) {
  const rig = appRig();
  rig.controller.onServerMessage({
    type: "hello.ack",
    turn: null,
    seq: null,
    payload: { ready: true, capabilities, max_attachment_bytes: maxBytes },
  });
  rig.transport.sent.length = 0;
  return rig;
}

const send = (rig, message) => rig.controller.onServerMessage({ turn: null, seq: null, ...message });

/** The last offer's ref, which the bridge echoes in every answer. */
const lastRef = (rig) => rig.transport.sent.findLast((f) => f.type === "attachment.offer").payload.ref;

/** Accept `ref`, then wait for the bytes the controller sends in answer. */
async function acceptAndSend(rig, ref, { id = ID, chunkBytes = 4 } = {}) {
  send(rig, { type: "attachment.accepted", payload: { ref, id, chunk_bytes: chunkBytes } });
  await rig.controller.uploads.get(ref);
}

/** The whole offer-to-stored exchange for the newest offer. */
async function finishUpload(rig, { id = ID } = {}) {
  const ref = lastRef(rig);
  await acceptAndSend(rig, ref, { id });
  const upload = rig.controller.state.attachments.find((one) => one.ref === ref);
  send(rig, { type: "attachment.stored", payload: { id, name: upload.name, bytes: upload.bytes } });
  return ref;
}

test("attachFile_aFile_offersItBeforeSendingAnything", async () => {
  const rig = rigWithStore();

  await rig.controller.attachFile(fakeFile("notes.md", new Uint8Array([1, 2, 3])));

  assert.deepEqual(
    rig.transport.sent.map((frame) => frame.type),
    ["attachment.offer"],
  );
  const [offer] = rig.transport.sent;
  assert.equal(offer.payload.name, "notes.md");
  assert.equal(offer.payload.bytes, 3);
  assert.equal(rig.controller.state.attachments[0].status, "offering");
});

test("attachFile_acceptedOffer_sendsTheBytesInChunksOfTheGivenSize", async () => {
  const rig = rigWithStore();
  const bytes = new Uint8Array([1, 2, 3, 4, 5, 6, 7]);

  await rig.controller.attachFile(fakeFile("a.bin", bytes));
  await acceptAndSend(rig, lastRef(rig));

  // 7 bytes at 4 per frame: two frames, the second final.
  assert.deepEqual(
    rig.transport.attachments.map((frame) => [frame.header.seq, frame.header.final, [...frame.bytes]]),
    [
      [0, false, [1, 2, 3, 4]],
      [1, true, [5, 6, 7]],
    ],
  );
  assert.equal(rig.controller.state.attachments[0].sent, 7);
});

test("attachFile_anEmptyFile_sendsOneFinalFrameWithNoBytes", async () => {
  const rig = rigWithStore();

  await rig.controller.attachFile(fakeFile("empty.txt", new Uint8Array()));
  await acceptAndSend(rig, lastRef(rig));

  assert.deepEqual(
    rig.transport.attachments.map((frame) => [frame.header.seq, frame.header.final, frame.bytes.length]),
    [[0, true, 0]],
  );
});

test("attachFile_aFileOverTheBridgesLimit_isRefusedWithoutAFrame", async () => {
  const rig = rigWithStore({ maxBytes: 4 });

  await rig.controller.attachFile(fakeFile("big.bin", new Uint8Array(9)));

  assert.deepEqual(rig.transport.sent, []);
  assert.match(rig.controller.state.error.message, /big\.bin/);
  assert.deepEqual(rig.controller.state.attachments, []);
});

test("attachFile_pastTheTrayLimit_isRefusedWithoutAFrame", async () => {
  const rig = rigWithStore();
  for (let n = 0; n < MAX_TRAY_ATTACHMENTS; n++) {
    await rig.controller.attachFile(fakeFile(`f${n}.md`, new Uint8Array([1])));
    await finishUpload(rig, { id: `id${n}00000` });
  }
  rig.transport.sent.length = 0;

  await rig.controller.attachFile(fakeFile("one-too-many.md", new Uint8Array([1])));

  assert.deepEqual(rig.transport.sent, []);
  assert.match(rig.controller.state.error.message, /10 files/);
});

test("attachFile_withoutTheCapability_isRefusedWithoutAFrame", async () => {
  // The paperclip is hidden, so this is a client out of step with the bridge.
  const rig = rigWithStore({ capabilities: { skills: true, files: true, attachments: false } });

  await rig.controller.attachFile(fakeFile("notes.md", new Uint8Array([1])));

  assert.deepEqual(rig.transport.sent, []);
  assert.deepEqual(rig.controller.state.attachments, []);
});

test("attachFile_aRefusalFromTheBridge_marksThatChipAndSendsNoBytes", async () => {
  const rig = rigWithStore();

  await rig.controller.attachFile(fakeFile("notes.md", new Uint8Array([1, 2, 3])));
  send(rig, { type: "attachment.refused", payload: { ref: lastRef(rig), message: "No room." } });

  assert.deepEqual(rig.transport.attachments, []);
  assert.equal(rig.controller.state.attachments[0].status, "failed");
  assert.equal(rig.controller.state.attachments[0].problem, "No room.");
});

test("attachFile_aConnectionThatDropsMidUpload_saysSoOnTheChip", async () => {
  const rig = rigWithStore();

  await rig.controller.attachFile(fakeFile("notes.md", new Uint8Array([1, 2, 3])));
  rig.controller.onConnection("reconnecting");

  assert.equal(rig.controller.state.attachments[0].status, "failed");
  assert.match(rig.controller.state.attachments[0].problem, /connection/i);
});

test("removeAttachment_oneInTheTray_takesItOut", async () => {
  const rig = rigWithStore();
  await rig.controller.attachFile(fakeFile("notes.md", new Uint8Array([1])));
  const { ref } = rig.transport.sent[0].payload;

  rig.controller.removeAttachment(ref);

  assert.deepEqual(rig.controller.state.attachments, []);
});

test("turnContext_withAStoredAttachment_carriesItsId", async () => {
  const rig = rigWithStore();
  await rig.controller.attachFile(fakeFile("notes.md", new Uint8Array([1])));
  await finishUpload(rig);

  rig.controller.sendText("what is in this?");

  const begin = rig.transport.sent.find((frame) => frame.type === "turn.begin");
  assert.deepEqual(begin.payload.context.attachments, [ID]);
});

test("turnContext_withAnUploadStillGoing_leavesItOut", async () => {
  // The bridge would refuse an id that is still arriving, and the turn would
  // end saying so, which is a worse answer than sending without it.
  const rig = rigWithStore();
  await rig.controller.attachFile(fakeFile("notes.md", new Uint8Array([1])));

  rig.controller.sendText("hello");

  const begin = rig.transport.sent.find((frame) => frame.type === "turn.begin");
  assert.equal(begin.payload.context, undefined);
});
