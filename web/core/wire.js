/**
 * Browser <-> bridge wire framing: control frames and binary frames.
 *
 * Mirrors `onprem_jarvis.protocol` (the Python source of truth). Control frames are
 * JSON envelopes `{v, type, turn, seq, payload}`; audio and attachments travel
 * as binary frames `| uint32 BE header length | JSON header | bytes |`.
 * The bridge rejects unknown fields, so nothing optional is sent as null.
 *
 * An audio header says no `kind`, which is the shape every deployed bridge
 * already expects; an attachment header always says one, and that is what
 * tells the two apart.
 */

export const PROTOCOL_VERSION = 12;
export const MAX_HEADER_BYTES = 4096;

const LENGTH_PREFIX_BYTES = 4;
const PHASES = new Set(["idle", "receiving_audio", "transcribing", "agent_running", "synthesizing"]);

/** A frame broke the wire contract. The message says which field and why. */
export class ProtocolError extends Error {
  name = "ProtocolError";
}

/**
 * The peer speaks a different protocol version than this bundle.
 *
 * Separate from ProtocolError because it is the one rejection the listener can
 * act on: a mismatch is fixed by loading the matching client, not by correcting
 * the sender. `peerVersion` says which side is behind.
 */
export class ProtocolVersionError extends ProtocolError {
  name = "ProtocolVersionError";

  /**
   * @param {string} message
   * @param {number|undefined} peerVersion Version the peer declared, if readable.
   */
  constructor(message, peerVersion) {
    super(message);
    this.peerVersion = peerVersion;
  }
}

const isString = (v) => typeof v === "string";
const isBool = (v) => typeof v === "boolean";
const isOptionalBool = (v) => v === undefined || isBool(v);
const isPhase = (v) => PHASES.has(v);
const isStringList = (v) => Array.isArray(v) && v.every(isString);
const isEntries = (v) => v !== null && typeof v === "object" && Object.values(v).every((k) => k === "dir" || k === "file");
const isSkillList = (v) => Array.isArray(v) && v.every((s) => isString(s?.name) && isString(s?.description));
const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isOptional = (valid) => (v) => v === undefined || valid(v);
const isContext = (v) =>
  isObject(v) && isOptional(isStringList)(v.skills) && isOptional(isStringList)(v.files) && isOptional(isStringList)(v.attachments);
// One stored upload, named for a page that never saw it arrive.
const isAttachmentInfo = (v) => isObject(v) && isString(v.id) && isString(v.name) && isSeq(v.bytes);
const isAttachmentInfoList = (v) => Array.isArray(v) && v.every(isAttachmentInfo);
const isError = (v) => isObject(v) && isString(v.code) && isString(v.message) && isOptionalBool(v.retryable);
// What the agent offers beyond text turns (`onprem_jarvis.protocol` CapabilitiesPayload).
const isCapabilities = (v) => isObject(v) && isBool(v.skills) && isBool(v.files) && isOptionalBool(v.attachments);
// The latest turn's record, for a page that comes back (`onprem_jarvis.protocol` TurnRecordPayload).
const isTurnRecord = (v) =>
  isObject(v) &&
  isString(v.turn) &&
  isPhase(v.phase) &&
  isString(v.label) &&
  isOptional(isString)(v.heard) &&
  isOptional(isString)(v.reply) &&
  isOptionalBool(v.answered) &&
  isOptional(isSeq)(v.spoken) &&
  isOptional(isContext)(v.context) &&
  isOptional(isAttachmentInfoList)(v.attachments) &&
  isOptional(isError)(v.error);

// Payload schemas for frames the bridge may send to the browser. Browser-bound
// only: a server sending `turn.begin` is a contract violation, not a message.
const INBOUND_PAYLOADS = {
  "hello.ack": {
    ready: isBool,
    turn: isOptional(isTurnRecord),
    vault_root: isOptional(isString),
    max_attachment_bytes: isOptional((v) => Number.isInteger(v) && v > 0),
    capabilities: isOptional(isCapabilities),
  },
  transcript: { text: isString },
  "reply.delta": { text: isString },
  "reply.final": { text: isString },
  "reply.segment": { segment: (v) => isSeq(v), text: isString },
  status: { phase: isPhase, label: isString },
  error: { code: isString, message: isString, retryable: isOptionalBool },
  skills: { skills: isSkillList },
  "files.snapshot": { root: isString, roots: isStringList, epoch: isString, version: isSeq, hash: isString, entries: isEntries },
  // The bridge is still there; the transport consumes it (`transport.js`).
  heartbeat: {},
  // The bridge took the file and issued its id; the bytes follow as binary frames.
  "attachment.accepted": { ref: isString, id: isString, chunk_bytes: (v) => Number.isInteger(v) && v > 0 },
  // That upload is on disk under this name, which is not always the offered one.
  "attachment.stored": { id: isString, name: isString, bytes: isSeq },
  // One file will not be taken; the client's own ref says which chip.
  "attachment.refused": { ref: isString, message: isString },
  "files.delta": { root: isString, epoch: isString, base: isSeq, version: isSeq, hash: isString, patch: Array.isArray },
};

function dropNulls(object) {
  return Object.fromEntries(Object.entries(object).filter(([, v]) => v !== null && v !== undefined));
}

function isSeq(value) {
  return Number.isInteger(value) && value >= 0;
}

/**
 * Render a control frame.
 *
 * @param {string} type Message type, e.g. `turn.begin`.
 * @param {object} payload Payload; null fields are dropped.
 * @param {{turn?: string, seq?: number}} [envelope] Optional envelope fields.
 * @returns {string} JSON frame body.
 */
export function encodeControl(type, payload, envelope = {}) {
  return JSON.stringify(
    dropNulls({ v: PROTOCOL_VERSION, type, turn: envelope.turn, seq: envelope.seq, payload: dropNulls(payload) }),
  );
}

function checkPayload(type, payload) {
  if (payload === null || typeof payload !== "object") {
    throw new ProtocolError(`Frame '${type}' has no payload object.`);
  }
  for (const [field, valid] of Object.entries(INBOUND_PAYLOADS[type])) {
    if (!valid(payload[field])) {
      throw new ProtocolError(`Frame '${type}' has invalid payload.${field}: ${JSON.stringify(payload[field])}.`);
    }
  }
}

/**
 * Validate a control frame received from the bridge.
 *
 * @param {string} raw Frame body.
 * @returns {{type: string, turn: string|null, seq: number|null, payload: object}}
 * @throws {ProtocolError} Not JSON, wrong version, unknown type or bad payload.
 */
export function parseControl(raw) {
  let frame;
  try {
    frame = JSON.parse(raw);
  } catch (error) {
    throw new ProtocolError(`Control frame was not valid JSON: ${error.message}`);
  }
  if (frame?.v !== PROTOCOL_VERSION) {
    throw new ProtocolVersionError(
      `Control frame declares protocol version ${frame?.v}; this client speaks v${PROTOCOL_VERSION}. Reload the page to get the matching client.`,
      typeof frame?.v === "number" ? frame.v : undefined,
    );
  }
  if (!Object.hasOwn(INBOUND_PAYLOADS, frame.type)) {
    throw new ProtocolError(`Control frame type '${frame.type}' is not one the bridge may send in v${PROTOCOL_VERSION}.`);
  }
  if (frame.turn != null && !isString(frame.turn)) throw new ProtocolError("Control frame 'turn' must be a string.");
  if (frame.seq != null && !isSeq(frame.seq)) throw new ProtocolError("Control frame 'seq' must be a non-negative integer.");
  checkPayload(frame.type, frame.payload);
  return { type: frame.type, turn: frame.turn ?? null, seq: frame.seq ?? null, payload: frame.payload };
}

/**
 * Build a binary frame: the length-prefixed header, then the bytes.
 *
 * @param {object} header Serialised as it is given; the caller decides what
 *   may be left out, because audio and attachments differ there.
 * @param {Uint8Array} payload Passed through untouched.
 * @param {string} what The frame's name, for error messages.
 * @returns {Uint8Array}
 */
function encodeFrame(header, payload, what) {
  const headerBytes = new TextEncoder().encode(JSON.stringify(header));
  if (headerBytes.length > MAX_HEADER_BYTES) {
    throw new ProtocolError(`${what} header is ${headerBytes.length} bytes, over the ${MAX_HEADER_BYTES} limit.`);
  }
  const frame = new Uint8Array(LENGTH_PREFIX_BYTES + headerBytes.length + payload.length);
  new DataView(frame.buffer).setUint32(0, headerBytes.length, false);
  frame.set(headerBytes, LENGTH_PREFIX_BYTES);
  frame.set(payload, LENGTH_PREFIX_BYTES + headerBytes.length);
  return frame;
}

/**
 * Build a binary audio frame.
 *
 * @param {{turn: string, seq: number, final: boolean, mime?: string}} header
 * @param {Uint8Array} payload Raw audio, passed through untouched.
 * @returns {Uint8Array}
 */
export function encodeAudioFrame(header, payload) {
  return encodeFrame(dropNulls(header), payload, "Audio");
}

/** An id as the bridge issues them (`onprem_jarvis.protocol.attachments`). */
const ATTACHMENT_ID = /^[A-Za-z0-9_-]{8,64}$/;
/** Everything an attachment header may carry, and nothing else. */
const ATTACHMENT_HEADER_FIELDS = new Set(["kind", "id", "seq", "final"]);

/**
 * Build a binary attachment frame.
 *
 * The header is checked here rather than left to the bridge: its model forbids
 * unknown fields and constrains the id, so a bad header comes back as a
 * refused frame that names nothing. This names the field.
 *
 * @param {{id: string, seq: number, final?: boolean}} header The upload's id,
 *   as the bridge issued it, and this chunk's place in it.
 * @param {Uint8Array} payload Raw file bytes, passed through untouched.
 * @returns {Uint8Array}
 * @throws {ProtocolError} The header is not one the bridge would accept.
 */
export function encodeAttachmentFrame(header, payload) {
  if (!ATTACHMENT_ID.test(header?.id ?? "")) {
    throw new ProtocolError(`Attachment header 'id' is not one the bridge issues: ${JSON.stringify(header?.id)}.`);
  }
  if (!isSeq(header.seq)) {
    throw new ProtocolError(`Attachment header 'seq' must be a non-negative integer, got ${header.seq}.`);
  }
  if (!isOptionalBool(header.final)) throw new ProtocolError("Attachment header 'final' must be a boolean.");
  const extra = Object.keys(header).filter((field) => !ATTACHMENT_HEADER_FIELDS.has(field));
  if (extra.length > 0) {
    throw new ProtocolError(`Attachment header has fields the bridge forbids: ${extra.join(", ")}.`);
  }
  // Nothing is left out: `kind` is the frame's only discriminator, and the
  // name and type were declared in the offer, so no user content is here.
  return encodeFrame({ kind: "attachment", id: header.id, seq: header.seq, final: header.final ?? false }, payload, "Attachment");
}

function asBytes(data) {
  return data instanceof ArrayBuffer ? new Uint8Array(data) : new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
}

function checkAudioHeader(header) {
  if (header?.kind !== undefined && header.kind !== "audio") {
    throw new ProtocolError(`Binary frame is a '${header.kind}' frame, not audio; it must not be played.`);
  }
  if (!isString(header?.turn) || header.turn === "") throw new ProtocolError("Audio header has no usable 'turn'.");
  if (!isSeq(header.seq)) throw new ProtocolError(`Audio header 'seq' must be a non-negative integer, got ${header.seq}.`);
  if (!isOptionalBool(header.final)) throw new ProtocolError("Audio header 'final' must be a boolean.");
  if (header.mime !== undefined && !isString(header.mime)) throw new ProtocolError("Audio header 'mime' must be a string.");
  if (header.segment !== undefined && !isSeq(header.segment)) {
    throw new ProtocolError(`Audio header 'segment' must be a non-negative integer, got ${header.segment}.`);
  }
  if (!isOptionalBool(header.segment_final)) throw new ProtocolError("Audio header 'segment_final' must be a boolean.");
  if (header.segment_final && header.segment === undefined) {
    throw new ProtocolError("Audio header sets 'segment_final' without saying which 'segment' ends.");
  }
}

/**
 * Split a binary frame into its parsed header and its payload.
 *
 * @param {ArrayBuffer|Uint8Array} data Bytes of one WebSocket binary frame.
 * @param {string} what The frame's name, for error messages.
 * @returns {{header: object, payload: Uint8Array}}
 * @throws {ProtocolError} Truncated frame, corrupt length prefix or bad JSON.
 */
function splitFrame(data, what) {
  const frame = asBytes(data);
  if (frame.length < LENGTH_PREFIX_BYTES) {
    throw new ProtocolError(`${what} frame is ${frame.length} bytes, too short for the length prefix.`);
  }
  const headerLength = new DataView(frame.buffer, frame.byteOffset, frame.byteLength).getUint32(0, false);
  if (headerLength > MAX_HEADER_BYTES) {
    throw new ProtocolError(`${what} frame declares a ${headerLength}-byte header; the length prefix is probably corrupt.`);
  }
  const headerEnd = LENGTH_PREFIX_BYTES + headerLength;
  if (frame.length < headerEnd) {
    throw new ProtocolError(`${what} frame declares a ${headerLength}-byte header but was truncated in transit.`);
  }
  let header;
  try {
    header = JSON.parse(new TextDecoder().decode(frame.subarray(LENGTH_PREFIX_BYTES, headerEnd)));
  } catch (error) {
    throw new ProtocolError(`${what} frame header was not valid JSON: ${error.message}`);
  }
  return { header, payload: frame.subarray(headerEnd) };
}

/**
 * What a binary frame carries: `audio`, `attachment`, or something newer.
 *
 * An audio header says no `kind`, because audio was the only binary frame
 * before v11; anything else names itself. A kind this bundle does not know is
 * returned as it is rather than guessed at, so a caller refuses it instead of
 * reading a file as audio and playing it.
 *
 * @param {ArrayBuffer|Uint8Array} data Bytes of one WebSocket binary frame.
 * @returns {string}
 */
export function peekKind(data) {
  const { header } = splitFrame(data, "Binary");
  if (header === null || typeof header !== "object") {
    throw new ProtocolError("Binary frame header is not an object.");
  }
  return header.kind ?? "audio";
}

/**
 * Split a binary audio frame into header and payload.
 *
 * @param {ArrayBuffer|Uint8Array} data Bytes of one WebSocket binary frame.
 * @returns {{header: {turn: string, seq: number, final: boolean, mime?: string}, payload: Uint8Array}}
 * @throws {ProtocolError} Truncated frame, corrupt length prefix or bad header.
 */
export function decodeAudioFrame(data) {
  const { header, payload } = splitFrame(data, "Audio");
  checkAudioHeader(header);
  return { header: { ...header, final: header.final ?? false }, payload };
}

/**
 * Split a binary attachment frame into header and payload.
 *
 * Only a bridge needs this; a client sends attachments and never receives
 * them. It exists here because the stub bridge speaks the same contract
 * (`tests/unit/web/stub/`), and because the two halves of a codec belong
 * together.
 *
 * @param {ArrayBuffer|Uint8Array} data Bytes of one WebSocket binary frame.
 * @returns {{header: {id: string, seq: number, final: boolean}, payload: Uint8Array}}
 * @throws {ProtocolError} Truncated frame, corrupt length prefix or bad header.
 */
export function decodeAttachmentFrame(data) {
  const { header, payload } = splitFrame(data, "Attachment");
  if (header?.kind !== "attachment") {
    throw new ProtocolError(`Attachment frame header says kind '${header?.kind}'.`);
  }
  if (!ATTACHMENT_ID.test(header.id ?? "")) {
    throw new ProtocolError(`Attachment frame header has no usable 'id': ${JSON.stringify(header?.id)}.`);
  }
  if (!isSeq(header.seq)) {
    throw new ProtocolError(`Attachment frame header 'seq' must be a non-negative integer, got ${header.seq}.`);
  }
  if (!isOptionalBool(header.final)) throw new ProtocolError("Attachment frame header 'final' must be a boolean.");
  return { header: { id: header.id, seq: header.seq, final: header.final ?? false }, payload };
}
