// Minimal RFC 6455 framing for the stub bridge. Node ships a WebSocket client
// but no server, and the web slice takes no npm dependencies.

import { createHash } from "node:crypto";

const GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";

export const OPCODE = Object.freeze({ CONTINUATION: 0, TEXT: 1, BINARY: 2, CLOSE: 8, PING: 9, PONG: 10 });

/** The Sec-WebSocket-Accept value for a client's Sec-WebSocket-Key. */
export function acceptKey(key) {
  return createHash("sha1").update(key + GUID).digest("base64");
}

/** One unmasked, unfragmented server frame. */
export function encodeFrame(opcode, payload) {
  const length = payload.length;
  let head;
  if (length < 126) {
    head = Buffer.from([0x80 | opcode, length]);
  } else if (length < 65536) {
    head = Buffer.alloc(4);
    head.writeUInt16BE(length, 2);
    head[1] = 126;
  } else {
    head = Buffer.alloc(10);
    head.writeBigUInt64BE(BigInt(length), 2);
    head[1] = 127;
  }
  head[0] = 0x80 | opcode;
  return Buffer.concat([head, payload]);
}

function parseHeader(buffer) {
  if (buffer.length < 2) return null;
  const fin = (buffer[0] & 0x80) !== 0;
  const opcode = buffer[0] & 0x0f;
  const masked = (buffer[1] & 0x80) !== 0;
  let length = buffer[1] & 0x7f;
  let offset = 2;
  if (length === 126) {
    if (buffer.length < 4) return null;
    length = buffer.readUInt16BE(2);
    offset = 4;
  } else if (length === 127) {
    if (buffer.length < 10) return null;
    length = Number(buffer.readBigUInt64BE(2));
    offset = 10;
  }
  const maskOffset = offset;
  if (masked) offset += 4;
  if (buffer.length < offset + length) return null;
  return { fin, opcode, masked, maskOffset, offset, length };
}

/** Accumulates socket bytes and yields whole messages. */
export class FrameReader {
  constructor() {
    this.buffer = Buffer.alloc(0);
    this.fragments = null;
  }

  /** @returns {{opcode: number, payload: Buffer}[]} Messages completed by this push. */
  push(bytes) {
    this.buffer = Buffer.concat([this.buffer, bytes]);
    const messages = [];
    for (let header = parseHeader(this.buffer); header !== null; header = parseHeader(this.buffer)) {
      const payload = Buffer.from(this.buffer.subarray(header.offset, header.offset + header.length));
      if (header.masked) {
        const mask = this.buffer.subarray(header.maskOffset, header.maskOffset + 4);
        for (let i = 0; i < payload.length; i++) payload[i] ^= mask[i % 4];
      }
      this.buffer = this.buffer.subarray(header.offset + header.length);
      const message = this.assemble(header, payload);
      if (message !== null) messages.push(message);
    }
    return messages;
  }

  assemble({ fin, opcode }, payload) {
    if (opcode >= OPCODE.CLOSE) return { opcode, payload };
    if (opcode !== OPCODE.CONTINUATION) this.fragments = { opcode, parts: [] };
    this.fragments.parts.push(payload);
    if (!fin) return null;
    const message = { opcode: this.fragments.opcode, payload: Buffer.concat(this.fragments.parts) };
    this.fragments = null;
    return message;
  }
}
