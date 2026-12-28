/**
 * The smallest client there is: a text box, one button, and the reply. It
 * proves a shell needs nothing from the client core but its public API
 * (`../index.js`), and it is the starting point for a new shell.
 *
 * `minimal.html` runs it in a browser; `tests/unit/web/stub/minimal_shell.mjs`
 * runs this same module headless against the stub bridge.
 */

import { createClient, voicePhase } from "../index.js";

/**
 * What this shell shows of the state: the phase, whether Send works, whether
 * a turn is still open (its voice may still be arriving), and the latest reply.
 *
 * @param {object} state From the core.
 * @returns {{phase: string, canSend: boolean, open: boolean, reply: string|null}}
 */
export function summarize(state) {
  const reply = state.entries.findLast((entry) => entry.role === "agent")?.text ?? null;
  const canSend = state.connection === "open" && state.ready && (state.turn === null || state.answered);
  return { phase: voicePhase(state), canSend, open: state.turn !== null, reply };
}

/**
 * Start the minimal shell.
 *
 * @param {object} options
 * @param {string} options.bridgeUrl The bridge's `http(s)://host[:port]`.
 * @param {object} options.platform The host's APIs (`browserPlatform(window)`).
 * @param {(view: ReturnType<typeof summarize>) => void} options.show Draws each change.
 * @returns {{send: (text: string) => void, close: () => void}}
 */
export function startMinimal({ bridgeUrl, platform, show }) {
  const client = createClient({ bridgeUrl, platform, onState: (state) => show(summarize(state)) });
  client.start();
  return { send: (text) => client.controller.sendText(text), close: () => client.close() };
}
