// The client's half of the attachment wire contract, mirroring
// `tests/unit/protocol/test_attachments.py`. A disagreement between the two
// is a frame the bridge refuses, so the cases are deliberately the same ones.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  MAX_HEADER_BYTES,
  PROTOCOL_VERSION,
  ProtocolError,
  decodeAudioFrame,
  encodeAttachmentFrame,
  encodeAudioFrame,
  encodeControl,
  parseControl,
} from "../../../../web/core/wire.js";

const ID = "abc123XYZ";
const header = (over = {}) => ({ id: ID, seq: 0, final: false, ...over });
const textOf = (frame) => new TextDecoder().decode(frame);

test("protocolVersion_isAtLeast11_becauseAClientNowSendsAttachments", () => {
  // Both sides must move together: a mismatch makes the page refuse to
  // connect, which is the point of the bump. Attachments arrived in v11 and
  // stay; the exact version is pinned once, in transport_framing.test.mjs.
  assert.ok(PROTOCOL_VERSION >= 11);
});

test("encodeAttachmentFrame_anyFrame_saysItIsAnAttachment", () => {
  const frame = encodeAttachmentFrame(header(), new Uint8Array([1, 2, 3]));

  assert.match(textOf(frame), /"kind":"attachment"/);
});

test("encodeAttachmentFrame_aPayload_passesItThroughUntouched", () => {
  const payload = new Uint8Array([0, 1, 2, 255, 10]);
  const frame = encodeAttachmentFrame(header({ seq: 7, final: true }), payload);

  const headerLength = new DataView(frame.buffer, frame.byteOffset).getUint32(0, false);
  const sent = JSON.parse(textOf(frame.subarray(4, 4 + headerLength)));
  assert.deepEqual(sent, { kind: "attachment", id: ID, seq: 7, final: true });
  assert.deepEqual([...frame.subarray(4 + headerLength)], [...payload]);
});

test("encodeAudioFrame_stillSaysNoKind_soAnOlderBridgeSeesWhatItAlwaysSaw", () => {
  const frame = encodeAudioFrame({ turn: "t-1", seq: 0 }, new Uint8Array([1]));

  assert.doesNotMatch(textOf(frame), /kind/);
});

test("decodeAudioFrame_anAttachmentFrame_isRefusedRatherThanMisread", () => {
  const frame = encodeAttachmentFrame(header(), new Uint8Array([1]));

  assert.throws(() => decodeAudioFrame(frame), ProtocolError);
});

test("encodeAttachmentFrame_noId_isRefusedBeforeItIsSent", () => {
  assert.throws(() => encodeAttachmentFrame({ seq: 0 }, new Uint8Array()), ProtocolError);
});

test("encodeAttachmentFrame_anIdTheBridgeWouldNotIssue_isRefused", () => {
  for (const id of ["", "short", "../../etc/passwd", "a".repeat(65)]) {
    assert.throws(() => encodeAttachmentFrame(header({ id }), new Uint8Array()), ProtocolError, id);
  }
});

test("encodeAttachmentFrame_aNegativeSequence_isRefused", () => {
  assert.throws(() => encodeAttachmentFrame(header({ seq: -1 }), new Uint8Array()), ProtocolError);
});

test("encodeAttachmentFrame_anExtraField_isRefusedBecauseTheBridgeForbidsIt", () => {
  // The bridge's header is `extra="forbid"`, so a stray field would be
  // rejected there. Refusing it here names the field instead.
  assert.throws(
    () => encodeAttachmentFrame(header({ name: "secret.pdf" }), new Uint8Array()),
    ProtocolError,
  );
});

test("encodeAttachmentFrame_aFinalFrame_mayCarryNoBytes", () => {
  const frame = encodeAttachmentFrame(header({ final: true }), new Uint8Array());

  assert.match(textOf(frame), /"final":true/);
});

test("maxHeaderBytes_matchesTheBridge", () => {
  assert.equal(MAX_HEADER_BYTES, 4096);
});

test("parseControl_attachmentAccepted_isAFrameTheBridgeMaySend", () => {
  const raw = encodeControl("attachment.accepted", { ref: "r1", id: ID, chunk_bytes: 262144 });

  const frame = parseControl(raw);

  assert.deepEqual(frame.payload, { ref: "r1", id: ID, chunk_bytes: 262144 });
});

test("parseControl_attachmentStored_isAFrameTheBridgeMaySend", () => {
  const raw = encodeControl("attachment.stored", { id: ID, name: "notes.md", bytes: 12 });

  assert.deepEqual(parseControl(raw).payload, { id: ID, name: "notes.md", bytes: 12 });
});

test("parseControl_attachmentAcceptedWithoutAChunkSize_isRefused", () => {
  const raw = encodeControl("attachment.accepted", { ref: "r1", id: ID });

  assert.throws(() => parseControl(raw), ProtocolError);
});

test("parseControl_attachmentOffer_isRefusedBecauseOnlyAClientSendsIt", () => {
  const raw = encodeControl("attachment.offer", { ref: "r1", name: "a.md", bytes: 1 });

  assert.throws(() => parseControl(raw), /not one the bridge may send/);
});

test("parseControl_aRecordNamingItsAttachments_isAccepted", () => {
  const raw = encodeControl("hello.ack", {
    ready: true,
    turn: {
      turn: "t-1",
      phase: "agent_running",
      label: "Working",
      context: { attachments: [ID] },
      attachments: [{ id: ID, name: "notes.md", bytes: 12 }],
    },
  });

  assert.deepEqual(parseControl(raw).payload.turn.attachments, [{ id: ID, name: "notes.md", bytes: 12 }]);
});

test("parseControl_aRecordWhoseAttachmentsAreNotNamed_isRefused", () => {
  const raw = encodeControl("hello.ack", {
    ready: true,
    turn: { turn: "t-1", phase: "idle", label: "Ready", attachments: [{ id: ID }] },
  });

  assert.throws(() => parseControl(raw), ProtocolError);
});
