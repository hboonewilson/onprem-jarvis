// Stub bridge: serves web/ and replays canned protocol frames on /ws.
// Never touches the real bridge or the speech models. Run on the laptop:
//
//   node tests/unit/web/stub/server.mjs [--port 8765] [--tts file.ogg] [--step-ms 300]
//                                       [--vault-root /path] [--capabilities skills,files|files|none]
//
// then open http://localhost:8765 (localhost is a secure context, so the mic works).

import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

import { PROTOCOL_VERSION, ProtocolError, decodeAudioFrame } from "../../../../web/core/transport.js";
import { decodeAttachmentFrame, peekKind } from "../../../../web/core/wire.js";
import { StubHistory } from "./history.mjs";
import { StubScript } from "./script.mjs";
import { FrameReader, OPCODE, acceptKey, encodeFrame } from "./ws.mjs";

const HERE = fileURLToPath(new URL(".", import.meta.url));
export const WEB_ROOT = resolve(HERE, "../../../../web");
export const DEFAULT_TTS = join(HERE, "fixtures/tone.ogg");
const CONTENT_TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2" };
/**
 * Byte for byte what the bridge sends (`CSP` in `src/onprem_jarvis/bridge/server.py`).
 *
 * The stub serves the real page, so it must serve the real policy: an inline
 * `<script>` or `style=` attribute that crept back in is silent except in the
 * browser console, which is what `tests/browser/` watches.
 */
export const CSP = "default-src 'self'; media-src 'self' blob: data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'";

const log = (event, fields = {}) => console.log(JSON.stringify({ event, ...fields }));

async function serveStatic(request, response) {
  const path = normalize(join(WEB_ROOT, new URL(request.url, "http://x").pathname));
  const file = path.endsWith("/") ? join(path, "index.html") : path;
  if (!file.startsWith(WEB_ROOT)) return void response.writeHead(403).end();
  try {
    const body = await readFile(file);
    response.writeHead(200, {
      "content-type": CONTENT_TYPES[extname(file)] ?? "application/octet-stream",
      "content-security-policy": CSP,
      "x-content-type-options": "nosniff",
    });
    response.end(body);
  } catch {
    response.writeHead(404).end();
  }
}

/**
 * Read `--capabilities` as the bridge's `AGENT_BACKEND` effectively declares it.
 *
 * @param {string|undefined} raw A comma-separated list: `skills,files`, `files`,
 *   or `none` (also the empty string) for a backend like echo that offers neither.
 * @returns {{skills: boolean, files: boolean}|undefined} Undefined when the flag
 *   was not given, so the stub keeps its own default of both.
 */
export function parseCapabilities(raw) {
  if (raw === undefined) return undefined;
  const named = new Set(raw.split(",").map((part) => part.trim()).filter((part) => part !== ""));
  return { skills: named.has("skills"), files: named.has("files") };
}

// The stub reads client control frames loosely: it only needs type, turn and payload.
function readClientControl(text) {
  const frame = JSON.parse(text);
  return { type: frame.type, turn: frame.turn ?? null, payload: frame.payload ?? {} };
}

/** As the real bridge does (`onprem_jarvis.bridge.session_liveness.HEARTBEAT_S`), so the page's watchdog stays quiet. */
const HEARTBEAT_MS = 10_000;
const HEARTBEAT = JSON.stringify({ v: PROTOCOL_VERSION, type: "heartbeat", payload: {} });

function handleSocket(socket, script) {
  const reader = new FrameReader();
  const timers = new Set();
  const beating = setInterval(() => socket.write(encodeFrame(OPCODE.TEXT, Buffer.from(HEARTBEAT))), HEARTBEAT_MS);
  const run = (steps) => {
    for (const step of steps) {
      const timer = setTimeout(() => {
        timers.delete(timer);
        if (!script.isActive(step.turn)) return;
        if (step.drop) {
          log("stub.socket.dropped", { turn: step.turn });
          socket.destroy();
        } else {
          const opcode = typeof step.send === "string" ? OPCODE.TEXT : OPCODE.BINARY;
          socket.write(encodeFrame(opcode, Buffer.from(step.send)));
        }
      }, step.afterMs);
      timers.add(timer);
    }
  };
  socket.on("data", (bytes) => {
    for (const { opcode, payload } of reader.push(bytes)) {
      if (opcode === OPCODE.TEXT) {
        const message = readClientControl(payload.toString("utf8"));
        log("stub.frame.received", { type: message.type, turn: message.turn });
        run(script.onControl(message));
      } else if (opcode === OPCODE.BINARY) {
        try {
          // Audio says no kind; an attachment names itself (`wire.js`).
          if (peekKind(payload) === "attachment") {
            const frame = decodeAttachmentFrame(payload);
            log("stub.attachment.received", { ...frame.header, bytes: frame.payload.length });
            run(script.onAttachment(frame));
          } else {
            const frame = decodeAudioFrame(payload);
            log("stub.audio.received", { ...frame.header, bytes: frame.payload.length });
            run(script.onAudio(frame));
          }
        } catch (error) {
          if (!(error instanceof ProtocolError)) throw error;
          log("stub.binary.rejected", { reason: error.message });
        }
      } else if (opcode === OPCODE.PING) {
        socket.write(encodeFrame(OPCODE.PONG, payload));
      } else if (opcode === OPCODE.CLOSE) {
        socket.end(encodeFrame(OPCODE.CLOSE, Buffer.alloc(0)));
      }
    }
  });
  socket.on("close", () => {
    clearInterval(beating);
    for (const timer of timers) clearTimeout(timer);
  });
  socket.on("error", (error) => log("stub.socket.error", { error: error.code }));
}

/**
 * Start the stub. Resolves once listening.
 *
 * @param {{port?: number, ttsBytes: Uint8Array, stepMs?: number, vaultRoot?: string,
 *   capabilities?: {skills: boolean, files: boolean}}} options
 * @returns {Promise<import("node:http").Server>}
 */
export function startStub({ port = 8765, ttsBytes, stepMs = 300, vaultRoot, capabilities }) {
  // One history for every socket: a page that reconnects reads its transcript back.
  const history = new StubHistory();
  const server = createServer((request, response) => {
    const api = history.answer(decodeURIComponent(new URL(request.url, "http://x").pathname));
    if (api === null) return void serveStatic(request, response);
    response.writeHead(api.status, { "content-type": "application/json" }).end(JSON.stringify(api.body));
  });
  server.on("upgrade", (request, socket) => {
    if (new URL(request.url, "http://x").pathname !== "/ws") return void socket.destroy();
    socket.write(
      "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n" +
        `Sec-WebSocket-Accept: ${acceptKey(request.headers["sec-websocket-key"])}\r\n\r\n`,
    );
    log("stub.socket.opened");
    handleSocket(socket, new StubScript({ ttsBytes, stepMs, vaultRoot, history, capabilities }));
  });
  return new Promise((resolveListening) => server.listen(port, "127.0.0.1", () => resolveListening(server)));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { values } = parseArgs({
    options: {
      port: { type: "string", default: "8765" },
      tts: { type: "string", default: DEFAULT_TTS },
      "step-ms": { type: "string", default: "300" },
      "vault-root": { type: "string" },
      capabilities: { type: "string" },
    },
  });
  const ttsBytes = new Uint8Array(await readFile(values.tts));
  const server = await startStub({
    port: Number(values.port),
    ttsBytes,
    stepMs: Number(values["step-ms"]),
    vaultRoot: values["vault-root"],
    capabilities: parseCapabilities(values.capabilities),
  });
  log("stub.server.listening", { url: `http://localhost:${server.address().port}`, tts_bytes: ttsBytes.length });
}
