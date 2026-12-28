import assert from "node:assert/strict";
import { test } from "node:test";

import { SegmentAssembler } from "../../../web/core/player.js";
import { PROTOCOL_VERSION, decodeAudioFrame, encodeAudioFrame, parseControl } from "../../../web/core/transport.js";
import { StubHistory } from "./stub/history.mjs";
import { STUB_CAPABILITIES, STUB_MAX_ATTACHMENT_BYTES, StubScript } from "./stub/script.mjs";

const TTS = Uint8Array.from({ length: 40 }, (_, i) => i);

const script = () => new StubScript({ ttsBytes: TTS, stepMs: 10 });
const controls = (steps) => steps.filter((s) => typeof s.send === "string").map((s) => parseControl(s.send));
const audio = (steps) => steps.filter((s) => s.send instanceof Uint8Array).map((s) => decodeAudioFrame(s.send));
const begin = (turn, payload) => ({ v: PROTOCOL_VERSION, type: "turn.begin", turn, payload });

const hello = (stub) => controls(stub.onControl({ v: PROTOCOL_VERSION, type: "hello", payload: { v: PROTOCOL_VERSION } }));

test("hello_repliesReadyHelloAck", () => {
  const steps = script().onControl({ v: PROTOCOL_VERSION, type: "hello", payload: { v: PROTOCOL_VERSION } });

  assert.deepEqual(controls(steps), [
    {
      type: "hello.ack",
      turn: null,
      seq: null,
      payload: {
        ready: true,
        max_attachment_bytes: STUB_MAX_ATTACHMENT_BYTES,
        capabilities: STUB_CAPABILITIES,
      },
    },
  ]);
});

test("hello_namesTheVaultRoot_whenGivenOne", () => {
  const stub = new StubScript({ ttsBytes: TTS, stepMs: 10, vaultRoot: "/stub/vault" });

  const [ack] = hello(stub);

  assert.deepEqual(ack.payload, {
    ready: true,
    vault_root: "/stub/vault",
    max_attachment_bytes: STUB_MAX_ATTACHMENT_BYTES,
    capabilities: STUB_CAPABILITIES,
  });
});

test("hello_declaresWhateverBackendItWasToldToStandIn_for", () => {
  const capabilities = { skills: false, files: false };
  const stub = new StubScript({ ttsBytes: TTS, stepMs: 10, capabilities });

  assert.deepEqual(hello(stub)[0].payload.capabilities, capabilities);
});

test("skillsList_onABackendThatDeclaresNoSkills_isRefusedNotAnsweredEmpty", () => {
  const stub = new StubScript({ ttsBytes: TTS, stepMs: 10, capabilities: { skills: false, files: true } });

  const [answer] = controls(stub.onControl({ v: PROTOCOL_VERSION, type: "skills.list", payload: {} }));

  assert.equal(answer.type, "error");
});

test("filesSync_onABackendThatDeclaresNoFiles_isRefused", () => {
  const stub = new StubScript({ ttsBytes: TTS, stepMs: 10, capabilities: { skills: true, files: false } });

  const [answer] = controls(stub.onControl({ v: PROTOCOL_VERSION, type: "files.sync", payload: {} }));

  assert.equal(answer.type, "error");
});

test("skillsList_onABackendThatDeclaresThem_listsThem", () => {
  const [answer] = controls(script().onControl({ v: PROTOCOL_VERSION, type: "skills.list", payload: {} }));

  assert.equal(answer.type, "skills");
});

test("textTurn_repliesWithStatusDeltasFinalTtsThenIdle", () => {
  const steps = script().onControl(begin("t-1", { mode: "text", text: "hi" }));

  const types = controls(steps).map((m) => m.type);
  assert.equal(types[0], "status");
  assert.ok(types.includes("reply.delta"));
  assert.ok(types.indexOf("reply.final") > types.lastIndexOf("reply.delta"));
  assert.deepEqual(controls(steps).at(-1).payload, { phase: "idle", label: "" });
});

test("textTurn_captionsTheSegmentBeforeItsAudio_asTheBridgeDoes", () => {
  const steps = script().onControl(begin("t-1", { mode: "text", text: "hi" }));

  const caption = steps.findIndex((s) => typeof s.send === "string" && parseControl(s.send).type === "reply.segment");
  const firstAudio = steps.findIndex((s) => s.send instanceof Uint8Array);
  assert.ok(caption !== -1 && caption < firstAudio);
  assert.deepEqual(parseControl(steps[caption].send).payload, { segment: 0, text: "You said: hi. This is the stub bridge." });
});

test("textTurn_deltasConcatenateToFinalText", () => {
  const messages = controls(script().onControl(begin("t-1", { mode: "text", text: "hi" })));

  const deltas = messages.filter((m) => m.type === "reply.delta").map((m) => m.payload.text).join("");
  assert.equal(deltas, messages.find((m) => m.type === "reply.final").payload.text);
});

test("textTurn_ttsChunksArriveOutOfOrderWithADuplicate", () => {
  const frames = audio(script().onControl(begin("t-1", { mode: "text", text: "hi" })));

  const seqs = frames.map((f) => f.header.seq);
  assert.notDeepEqual(seqs, [...seqs].sort((a, b) => a - b));
  assert.ok(new Set(seqs).size < seqs.length, "expected a duplicated seq");
  assert.ok(frames.every((f) => f.header.turn === "t-1"));
});

test("textTurn_ttsChunksReassembledBySeq_equalTheOriginalBytes", () => {
  const assembler = new SegmentAssembler();

  for (const { header, payload } of audio(script().onControl(begin("t-1", { mode: "text", text: "hi" })))) {
    assembler.push(header, payload);
  }

  const [segment, ...rest] = assembler.takeReady();
  assert.deepEqual(rest, []);
  assert.equal(assembler.ended, true);
  assert.deepEqual([...new Uint8Array(Buffer.concat(segment))], [...TTS]);
});

test("steps_areScheduledInNonDecreasingTime", () => {
  const steps = script().onControl(begin("t-1", { mode: "text", text: "hi" }));

  const times = steps.map((s) => s.afterMs);
  assert.deepEqual(times, [...times].sort((a, b) => a - b));
});

test("dropCommand_streamsPartOfAReplyThenDropsTheSocket", () => {
  const steps = script().onControl(begin("t-1", { mode: "text", text: "/drop" }));

  assert.equal(steps.at(-1).drop, true);
  assert.equal(controls(steps).some((m) => m.type === "reply.final"), false);
});

test("errorCommand_sendsRetryableTurnError", () => {
  const messages = controls(script().onControl(begin("t-1", { mode: "text", text: "/error" })));

  assert.deepEqual(messages.at(-1), {
    type: "error",
    turn: "t-1",
    seq: null,
    payload: { code: "stub_error", message: "The stub bridge failed this turn on purpose.", retryable: true },
  });
});

test("voiceTurn_beginAlone_repliesOnlyReceivingStatus", () => {
  const messages = controls(script().onControl(begin("t-1", { mode: "voice" })));

  assert.deepEqual(messages.map((m) => m.payload.phase), ["receiving_audio"]);
});

test("voiceTurn_finalAudioChunk_transcriptReportsBytesAndMime", () => {
  const stub = script();
  stub.onControl(begin("t-1", { mode: "voice" }));
  stub.onAudio(decodeAudioFrame(encodeAudioFrame({ turn: "t-1", seq: 0, final: false, mime: "audio/mp4" }, TTS)));

  const steps = stub.onAudio(decodeAudioFrame(encodeAudioFrame({ turn: "t-1", seq: 1, final: true, mime: "audio/mp4" }, new Uint8Array())));

  const transcript = controls(steps).find((m) => m.type === "transcript");
  assert.equal(transcript.payload.text, "(stub) heard 40 bytes of audio/mp4");
});

test("voiceTurn_audioForUnknownTurn_isIgnored", () => {
  const steps = script().onAudio(decodeAudioFrame(encodeAudioFrame({ turn: "x", seq: 0, final: true }, TTS)));

  assert.deepEqual(steps, []);
});

test("abort_deactivatesTheTurnSoPendingStepsAreSuppressed", () => {
  const stub = script();
  stub.onControl(begin("t-1", { mode: "text", text: "hi" }));

  stub.onControl({ v: PROTOCOL_VERSION, type: "turn.abort", turn: "t-1", payload: {} });

  assert.equal(stub.isActive("t-1"), false);
});

test("sessionNew_dropsTheTurnInFlight", () => {
  const stub = script();
  stub.onControl(begin("t-1", { mode: "text", text: "hi" }));

  stub.onControl({ v: PROTOCOL_VERSION, type: "session.new", payload: {} });

  assert.equal(stub.isActive("t-1"), false);
});

test("sessionNew_whenIdle_saysNothing", () => {
  assert.deepEqual(script().onControl({ v: PROTOCOL_VERSION, type: "session.new", payload: {} }), []);
});

test("newTurn_supersedesThePreviousOne", () => {
  const stub = script();
  stub.onControl(begin("t-1", { mode: "text", text: "hi" }));

  stub.onControl(begin("t-2", { mode: "text", text: "again" }));

  assert.equal(stub.isActive("t-1"), false);
  assert.equal(stub.isActive("t-2"), true);
});

test("unknownControl_returnsProtocolError", () => {
  const messages = controls(script().onControl({ v: PROTOCOL_VERSION, type: "nope", payload: {} }));

  assert.equal(messages[0].payload.code, "unsupported_type");
});

test("clientLog_isAcceptedSilently", () => {
  const payload = { event: "player.playback.failed", level: "error", fields: {} };

  assert.deepEqual(script().onControl({ v: PROTOCOL_VERSION, type: "client.log", payload }), []);
});

test("skillsList_isAnsweredWithTheStubSkills", () => {
  const messages = controls(script().onControl({ v: PROTOCOL_VERSION, type: "skills.list", payload: {} }));

  assert.deepEqual(messages.map((m) => m.type), ["skills"]);
  assert.equal(messages[0].payload.skills.length, 2);
});

test("filesSync_isAnsweredWithTheStubTree", () => {
  const messages = controls(script().onControl({ v: PROTOCOL_VERSION, type: "files.sync", payload: {} }));

  assert.deepEqual(messages.map((m) => m.type), ["files.snapshot"]);
  assert.equal(messages[0].payload.entries["notes/ideas.md"], "file");
});

test("textTurn_isKeptInTheHistory_withItsSkillsAndFiles", () => {
  const history = new StubHistory({ now: () => "2026-10-22T12:00:00Z" });
  const stub = new StubScript({ ttsBytes: TTS, stepMs: 10, history });

  stub.onControl(begin("t-1", { mode: "text", text: "hi", context: { skills: ["github"], files: ["/stub/vault/a.md"] } }));

  const [kept] = history.current.turns;
  assert.deepEqual([kept.heard, kept.reply, kept.context], ["hi", "You said: hi. This is the stub bridge.", { skills: ["github"], files: ["/stub/vault/a.md"] }]);
});

test("sessionNew_startsAFreshSessionInTheHistory", () => {
  const history = new StubHistory();
  const stub = new StubScript({ ttsBytes: TTS, stepMs: 10, history });
  stub.onControl(begin("t-1", { mode: "text", text: "hi" }));

  stub.onControl({ v: PROTOCOL_VERSION, type: "session.new", payload: {} });

  assert.deepEqual([history.sessions.length, history.current.turns.length], [2, 0]);
});
