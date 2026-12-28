/**
 * Scripted runs of the core's real reducer, drawn as text: what the panel
 * would show after each step. Snapshot tests compare the drawings, so any
 * change to what the user sees shows up as a diff here, not on the phone.
 */

import { initialState, reduce } from "jarvis-core-state";
import type { State } from "jarvis-core";
import type { Panel } from "../src/panel.ts";

/** A frame from the bridge. */
export const server = (type: string, payload: object, turn: string | null = null) => ({
  type: "server.message",
  message: { type, turn, seq: null, payload },
});

/** One thing that happens, and the actions the core sees for it. */
export interface Step {
  does: string;
  actions: object[];
}

/** The panel as plain text: one block per step. */
export function draw(panel: Panel): string {
  const lines: string[] = [];
  const line = (label: string, text: string) => lines.push(`${(label ? `${label}:` : "").padEnd(8)}${text}`);
  line("status", panel.status);
  const main = `[${panel.main.label}]${panel.main.disabled ? " (disabled)" : ""}${panel.main.recording ? " (recording)" : ""}`;
  if (panel.hint) line("hint", panel.hint);
  if (panel.caption) line("caption", panel.caption);
  line("main", main);
  const { micMuted, voiceOn } = panel.controls;
  if (micMuted || !voiceOn) line("toggles", [micMuted ? "mic muted" : "", voiceOn ? "" : "voice off"].filter(Boolean).join(", "));
  if (panel.error) line("error", panel.error);
  if (panel.card) {
    const { title, excerpt, button, missed } = panel.card;
    line("card", `${title} | ${excerpt} | [${button}]${missed ? " (highlighted)" : ""}`);
  }
  line("header", `${panel.header.title} [New session]${panel.header.newDisabled ? " (disabled)" : ""} [${panel.header.pastLabel}]`);
  if (panel.past?.note) line("note", panel.past.note);
  if (panel.past?.reading) line("reading", `${panel.past.reading.title} | ${panel.past.reading.when}`);
  for (const item of panel.past?.sessions ?? []) {
    line("session", `${item.day} ${item.time} | ${item.title} | ${item.turns}${item.current ? " (now)" : ""}`);
  }
  for (const chip of panel.chips) line("chip", `${chip.name} (${chip.key})${panel.trayLocked ? " (with this turn)" : ""}`);
  for (const entry of panel.entries) {
    line(entry.role === "user" ? "you" : "agent", `${entry.text}${entry.note ? ` (${entry.note})` : ""}`);
    const chips = [...(entry.skills ?? []), ...(entry.files ?? []).map((f) => f.name)];
    if (chips.length > 0) line("", chips.map((c) => `[${c}]`).join(" "));
  }
  return lines.join("\n");
}

/**
 * Run `steps` from a fresh state and draw the panel after each.
 *
 * @param show Turns a state into the panel (`panel`).
 */
export function script(steps: Step[], show: (state: State) => Panel): string {
  let state = initialState();
  const blocks = [`-- start\n${draw(show(state as State))}`];
  for (const step of steps) {
    for (const action of step.actions) state = reduce(state, action);
    blocks.push(`-- ${step.does}\n${draw(show(state as State))}`);
  }
  return `\n${blocks.join("\n\n")}\n`;
}
