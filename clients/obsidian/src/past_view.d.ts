/**
 * Types for the web page's past-sessions view model (`web/past_view.js`),
 * which is pure; esbuild resolves `jarvis-past-view` to it.
 */

declare module "jarvis-past-view" {
  import type { Entry, State } from "jarvis-core";

  export interface PastItem {
    key: string;
    title: string;
    /** The session new turns go to. */
    current: boolean;
    /** "1 turn", "3 turns". */
    turns: string;
    /** Today, Yesterday, or the date. */
    day: string;
    time: string;
  }

  export interface PastViewModel {
    open: boolean;
    viewing: boolean;
    title: string;
    toggleLabel: string;
    note: string | null;
    list: PastItem[] | null;
    banner: { title: string; when: string } | null;
    entries: readonly Entry[] | null;
  }

  export function pastViewModel(state: State, now?: Date): PastViewModel;
}
