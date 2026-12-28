/**
 * The skill picker (plan-obsidian-plugin, slice 4): the agent's skills, as
 * the bridge lists them, offered for the next turn. Pure, like `panel.ts`;
 * `view.ts` shows it in a `SuggestModal`.
 */

import { MAX_TRAY_SKILLS, type State } from "jarvis-core";

export interface SkillOption {
  name: string;
  description: string;
  /** In the tray: picking it takes it out. */
  added: boolean;
  /** The tray is full: it cannot go in. */
  disabled: boolean;
}

const NOTES: Record<State["skills"]["status"], string> = {
  idle: "Loading skills…",
  loading: "Loading skills…",
  failed: "Couldn't load the agent's skills. Try again.",
  ready: "",
};

/**
 * What the picker offers for `state`, and what to say when it offers nothing.
 *
 * @param state From the core.
 */
export function skillPicker(state: State): { options: SkillOption[]; note: string } {
  const { status, items } = state.skills;
  const full = state.tray.length >= MAX_TRAY_SKILLS;
  const options = items.map(({ name, description }) => {
    const added = state.tray.includes(name);
    return { name, description, added, disabled: full && !added };
  });
  const note = status === "ready" && items.length === 0 ? "The agent has no skills." : NOTES[status];
  return { options, note };
}
