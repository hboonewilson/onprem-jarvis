import assert from "node:assert/strict";
import { test } from "node:test";

import { FrameReader, OPCODE, acceptKey, encodeFrame } from "./stub/ws.mjs";

// What a browser sends: masked, with the given opcode and FIN flag.
function clientFrame(opcode, payload, { fin = true, mask = [1, 2, 3, 4] } = {}) {
  const length = payload.length;
  const extended = length < 126 ? [] : length < 65536 ? [length >> 8, length & 255] : null;
  const lengthByte = length < 126 ? length : 126;
  const head = [(fin ? 0x80 : 0) | opcode, 0x80 | lengthByte, ...extended, ...mask];
  const body = payload.map((b, i) => b ^ mask[i % 4]);
  return Buffer.from([...head, ...body]);
}

test("acceptKey_rfc6455Example_matchesSpec", () => {
  assert.equal(acceptKey("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=");
});

test("encodeFrame_shortText_isUnmaskedWithFin", () => {
  const frame = encodeFrame(OPCODE.TEXT, Buffer.from("hi"));

  assert.deepEqual([...frame], [0x81, 2, 0x68, 0x69]);
});

test("encodeFrame_mediumBinary_uses16BitLength", () => {
  const frame = encodeFrame(OPCODE.BINARY, Buffer.alloc(300));

  assert.deepEqual([...frame.subarray(0, 4)], [0x82, 126, 1, 44]);
  assert.equal(frame.length, 304);
});

test("encodeFrame_largeBinary_uses64BitLength", () => {
  const frame = encodeFrame(OPCODE.BINARY, Buffer.alloc(70_000));

  assert.equal(frame[1], 127);
  assert.equal(frame.readBigUInt64BE(2), 70_000n);
});

test("frameReader_maskedText_isUnmasked", () => {
  const reader = new FrameReader();

  const frames = reader.push(clientFrame(OPCODE.TEXT, [...Buffer.from("hello")]));

  assert.deepEqual(frames.map((f) => [f.opcode, f.payload.toString()]), [[OPCODE.TEXT, "hello"]]);
});

test("frameReader_frameSplitAcrossPushes_isReassembled", () => {
  const reader = new FrameReader();
  const whole = clientFrame(OPCODE.BINARY, Array.from({ length: 200 }, (_, i) => i));

  const first = reader.push(whole.subarray(0, 5));
  const second = reader.push(whole.subarray(5));

  assert.equal(first.length, 0);
  assert.equal(second[0].payload.length, 200);
  assert.equal(second[0].payload[199], 199);
});

test("frameReader_twoFramesInOnePush_yieldsBoth", () => {
  const reader = new FrameReader();

  const frames = reader.push(Buffer.concat([clientFrame(OPCODE.TEXT, [97]), clientFrame(OPCODE.TEXT, [98])]));

  assert.deepEqual(frames.map((f) => f.payload.toString()), ["a", "b"]);
});

test("frameReader_fragmentedMessage_isJoinedUnderTheFirstOpcode", () => {
  const reader = new FrameReader();

  const frames = reader.push(
    Buffer.concat([
      clientFrame(OPCODE.BINARY, [1, 2], { fin: false }),
      clientFrame(OPCODE.CONTINUATION, [3], { fin: true }),
    ]),
  );

  assert.deepEqual(frames.map((f) => [f.opcode, [...f.payload]]), [[OPCODE.BINARY, [1, 2, 3]]]);
});

test("frameReader_controlFrameBetweenFragments_isDeliveredImmediately", () => {
  const reader = new FrameReader();

  const frames = reader.push(
    Buffer.concat([
      clientFrame(OPCODE.TEXT, [97], { fin: false }),
      clientFrame(OPCODE.PING, []),
      clientFrame(OPCODE.CONTINUATION, [98]),
    ]),
  );

  assert.deepEqual(frames.map((f) => f.opcode), [OPCODE.PING, OPCODE.TEXT]);
  assert.equal(frames[1].payload.toString(), "ab");
});
