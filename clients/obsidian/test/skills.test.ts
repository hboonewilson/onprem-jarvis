// The skill picker: what it offers, from the core's state.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { State } from "jarvis-core";
import { initialState, reduce } from "jarvis-core-state";
import { skillPicker } from "../src/skills.ts";
import { server } from "./screen.ts";

const SKILLS = [
  { name: "github", description: "Issues and pull requests." },
  { name: "weather", description: "Forecasts." },
];
const listed = () => reduce(initialState(), server("skills", { skills: SKILLS }));

test("the agent's skills are offered, the picked ones marked", () => {
  const state = reduce(listed(), { type: "tray.toggled", name: "github" });

  assert.deepEqual(skillPicker(state as State).options, [
    { name: "github", description: "Issues and pull requests.", added: true, disabled: false },
    { name: "weather", description: "Forecasts.", added: false, disabled: false },
  ]);
});

test("a full tray offers only what can come out", () => {
  const many = Array.from({ length: 9 }, (_, i) => ({ name: `s${i}`, description: "" }));
  let state = reduce(initialState(), server("skills", { skills: many }));
  for (let i = 0; i < 8; i++) state = reduce(state, { type: "tray.toggled", name: `s${i}` });

  const options = skillPicker(state as State).options;
  assert.deepEqual([options[0].disabled, options[8].disabled], [false, true]);
});

const notes = [
  { description: "while the list loads", state: () => reduce(initialState(), { type: "skills.requested" }), note: "Loading skills…" },
  { description: "when the bridge can't list them", state: () => reduce(initialState(), server("error", { code: "skills_unavailable", message: "x", retryable: true })), note: "Couldn't load the agent's skills. Try again." },
  { description: "when the agent has none", state: () => reduce(initialState(), server("skills", { skills: [] })), note: "The agent has no skills." },
  { description: "nothing once they are listed", state: listed, note: "" },
];

for (const c of notes) {
  test(`the picker says so ${c.description}`, () => {
    assert.equal(skillPicker(c.state() as State).note, c.note);
  });
}
