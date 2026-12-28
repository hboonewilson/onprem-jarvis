import assert from "node:assert/strict";
import { test } from "node:test";

import {
  PROTOCOL_VERSION,
  ProtocolError,
  ProtocolVersionError,
  decodeAudioFrame,
  encodeAudioFrame,
  encodeControl,
  parseControl,
} from "../../../../web/core/transport.js";

const bytes = (...values) => new Uint8Array(values);

test("encodeControl_withTurn_emitsEnvelopeWithVersionTypeTurnAndPayload", () => {
  const frame = JSON.parse(encodeControl("turn.begin", { mode: "text", text: "hi" }, { turn: "t-1" }));

  assert.deepEqual(frame, {
    v: PROTOCOL_VERSION,
    type: "turn.begin",
    turn: "t-1",
    payload: { mode: "text", text: "hi" },
  });
});

test("encodeControl_withoutTurnOrSeq_omitsThemBecauseTheBridgeRejectsUnknownNulls", () => {
  const frame = JSON.parse(encodeControl("hello", { v: PROTOCOL_VERSION }));

  assert.deepEqual(Object.keys(frame).sort(), ["payload", "type", "v"]);
});

test("encodeControl_payloadWithNullField_dropsTheNullField", () => {
  const frame = JSON.parse(encodeControl("turn.begin", { mode: "voice", text: null }, { turn: "t" }));

  assert.deepEqual(frame.payload, { mode: "voice" });
});

test("parseControl_validServerFrame_returnsTypedMessage", () => {
  const raw = JSON.stringify({ v: PROTOCOL_VERSION, type: "transcript", turn: "t-1", seq: 2, payload: { text: "hi" } });

  assert.deepEqual(parseControl(raw), {
    type: "transcript",
    turn: "t-1",
    seq: 2,
    payload: { text: "hi" },
  });
});

test("parseControl_frameWithoutTurn_returnsNullTurnAndSeq", () => {
  const message = parseControl(JSON.stringify({ v: PROTOCOL_VERSION, type: "hello.ack", payload: { ready: true } }));

  assert.equal(message.turn, null);
  assert.equal(message.seq, null);
});

test("parseControl_notJson_throwsProtocolError", () => {
  assert.throws(() => parseControl("{nope"), ProtocolError);
});

test("parseControl_wrongVersion_throwsProtocolErrorNamingTheVersion", () => {
  const raw = JSON.stringify({ v: 2, type: "status", payload: { phase: "idle", label: "" } });

  assert.throws(() => parseControl(raw), /version 2/);
});

// A mismatch is the one rejection the listener can act on, so it has to be
// told apart from a malformed frame: the remedy is reloading, not fixing.
test("parseControl_wrongVersion_throwsVersionErrorCarryingThePeersVersion", () => {
  const newer = PROTOCOL_VERSION + 1;
  const raw = JSON.stringify({ v: newer, type: "status", payload: { phase: "idle", label: "" } });

  assert.throws(
    () => parseControl(raw),
    (error) => error instanceof ProtocolVersionError && error.peerVersion === newer,
  );
});

test("parseControl_unknownTypeAtOurVersion_isNotAVersionError", () => {
  const raw = JSON.stringify({ v: PROTOCOL_VERSION, type: "tool.event", payload: {} });

  assert.throws(() => parseControl(raw), (error) => !(error instanceof ProtocolVersionError));
});

test("parseControl_unknownType_throwsProtocolError", () => {
  const raw = JSON.stringify({ v: PROTOCOL_VERSION, type: "tool.event", payload: {} });

  assert.throws(() => parseControl(raw), /tool\.event/);
});

test("parseControl_browserBoundTypeOnly_rejectsTurnBeginFromServer", () => {
  const raw = JSON.stringify({ v: PROTOCOL_VERSION, type: "turn.begin", payload: { mode: "text" } });

  assert.throws(() => parseControl(raw), ProtocolError);
});

test("parseControl_missingPayload_throwsProtocolError", () => {
  assert.throws(() => parseControl(JSON.stringify({ v: PROTOCOL_VERSION, type: "status" })), /payload/);
});

test("parseControl_payloadMissingRequiredField_throwsProtocolErrorNamingField", () => {
  const raw = JSON.stringify({ v: PROTOCOL_VERSION, type: "reply.final", payload: {} });

  assert.throws(() => parseControl(raw), /text/);
});

test("encodeAudioFrame_header_isBigEndianLengthPrefixedJsonThenPayload", () => {
  const frame = encodeAudioFrame({ turn: "t", seq: 0, final: false, mime: "audio/mp4" }, bytes(9, 8));

  const view = new DataView(frame.buffer, frame.byteOffset, frame.byteLength);
  const headerLength = view.getUint32(0, false);
  const header = JSON.parse(new TextDecoder().decode(frame.slice(4, 4 + headerLength)));
  assert.deepEqual(header, { turn: "t", seq: 0, final: false, mime: "audio/mp4" });
  assert.deepEqual([...frame.slice(4 + headerLength)], [9, 8]);
});

test("encodeAudioFrame_withoutMime_omitsMimeRatherThanGuessing", () => {
  const { header } = decodeAudioFrame(encodeAudioFrame({ turn: "t", seq: 1, final: true }, bytes()));

  assert.equal("mime" in header, false);
});

test("decodeAudioFrame_roundTrip_returnsHeaderAndPayload", () => {
  const frame = encodeAudioFrame({ turn: "t-9", seq: 3, final: true }, bytes(1, 2, 3));

  const { header, payload } = decodeAudioFrame(frame.buffer);

  assert.deepEqual(header, { turn: "t-9", seq: 3, final: true });
  assert.deepEqual([...payload], [1, 2, 3]);
});

test("decodeAudioFrame_tooShortForPrefix_throwsProtocolError", () => {
  assert.throws(() => decodeAudioFrame(bytes(0, 0).buffer), /too short/);
});

test("decodeAudioFrame_truncatedHeader_throwsProtocolError", () => {
  assert.throws(() => decodeAudioFrame(bytes(0, 0, 0, 50, 123).buffer), /truncated/);
});

test("decodeAudioFrame_oversizedDeclaredHeader_throwsProtocolError", () => {
  assert.throws(() => decodeAudioFrame(bytes(0, 1, 0, 0).buffer), /corrupt/);
});

test("decodeAudioFrame_negativeSeq_throwsProtocolError", () => {
  const frame = encodeAudioFrame({ turn: "t", seq: -1, final: false }, bytes());

  assert.throws(() => decodeAudioFrame(frame.buffer), /seq/);
});

test("decodeAudioFrame_missingTurn_throwsProtocolError", () => {
  const frame = encodeAudioFrame({ seq: 0, final: false }, bytes());

  assert.throws(() => decodeAudioFrame(frame.buffer), /turn/);
});

test("parseControl_replySegment_carriesItsSegmentAndText", () => {
  const raw = JSON.stringify({ v: PROTOCOL_VERSION, type: "reply.segment", turn: "t-1", payload: { segment: 2, text: "Hi." } });

  assert.deepEqual(parseControl(raw).payload, { segment: 2, text: "Hi." });
});

test("parseControl_replySegmentWithANegativeSegment_throwsProtocolError", () => {
  const raw = JSON.stringify({ v: PROTOCOL_VERSION, type: "reply.segment", payload: { segment: -1, text: "Hi." } });

  assert.throws(() => parseControl(raw), /segment/);
});

test("decodeAudioFrame_replySegmentHeader_roundTrips", () => {
  const header = { turn: "t", seq: 4, final: false, segment: 1, segment_final: true };

  assert.deepEqual(decodeAudioFrame(encodeAudioFrame(header, bytes(1)).buffer).header, header);
});

test("decodeAudioFrame_negativeSegment_throwsProtocolError", () => {
  const frame = encodeAudioFrame({ turn: "t", seq: 0, final: false, segment: -1 }, bytes());

  assert.throws(() => decodeAudioFrame(frame.buffer), /segment/);
});

test("decodeAudioFrame_segmentFinalWithoutASegment_throwsProtocolError", () => {
  const frame = encodeAudioFrame({ turn: "t", seq: 0, final: false, segment_final: true }, bytes());

  assert.throws(() => decodeAudioFrame(frame.buffer), /segment/);
});

const RECORD = {
  turn: "t-1",
  phase: "agent_running",
  label: "Thinking…",
  heard: "what time is it",
  context: { skills: ["weather"], files: [] },
  reply: "It is",
  answered: false,
  spoken: 0,
};
const helloAck = (turn) => JSON.stringify({ v: PROTOCOL_VERSION, type: "hello.ack", payload: { ready: true, turn } });

test("parseControl_helloAckWithTheLatestTurn_keepsItsRecord", () => {
  assert.deepEqual(parseControl(helloAck(RECORD)).payload.turn, RECORD);
});

test("parseControl_helloAckWithAFailedTurn_keepsItsError", () => {
  const error = { code: "agent_failed", message: "Try again.", retryable: true };

  assert.deepEqual(parseControl(helloAck({ ...RECORD, phase: "idle", error })).payload.turn.error, error);
});

for (const [name, bad] of [
  ["noTurnId", { ...RECORD, turn: 3 }],
  ["unknownPhase", { ...RECORD, phase: "dreaming" }],
  ["replyNotText", { ...RECORD, reply: 4 }],
  ["skillsNotAList", { ...RECORD, context: { skills: "weather", files: [] } }],
  ["errorWithoutMessage", { ...RECORD, error: { code: "x" } }],
  ["notAnObject", "t-1"],
  ["spokenNotACount", { ...RECORD, spoken: -1 }],
]) {
  test(`parseControl_helloAckTurnRecord_${name}_throwsProtocolError`, () => {
    assert.throws(() => parseControl(helloAck(bad)), /payload\.turn/);
  });
}

test("protocolVersion_isTwelveSinceAClientNowSaysWhichClientItIs", () => {
  // Pinned on both sides, so a bump is a deliberate edit and never a drift
  // (`onprem_jarvis.protocol.messages`). v12 added `hello`'s identity and
  // raised `client.log`'s field cap from 8 to 12; the cap is what forces the
  // bump, because a client truncating to 12 against a bridge that allows 8
  // loses its fullest frames.
  assert.equal(PROTOCOL_VERSION, 12);
});
