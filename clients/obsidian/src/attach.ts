/**
 * Notes and folders from the vault, attached to the next turn.
 *
 * Obsidian names a note by its vault-relative path; the agent reads it by the
 * path on its own machine. The bridge names the vault's folder there
 * (`state.vaultRoot`, from `BRIDGE_VAULT_ROOT`) and the core's `vaultPath`
 * joins the two. Chips show only the name, as the web page's do; the whole
 * path is the chip's tooltip.
 *
 * A note can travel two ways, and `noteRoute` decides which
 * (docs/plans/completed/plan-attachments.md):
 *
 * - **As a path**, when the bridge knows where this vault is. The agent then
 *   opens the live file and can write back to it, which is most of why "chat
 *   about this" is worth having.
 * - **As a copy**, when it does not. The agent gets a snapshot it cannot
 *   edit, which is a real loss — and it is what lets the plug-in work against
 *   a bridge on another machine at all, which it could not do before.
 */

import { MAX_TRAY_FILES, vaultPath, type State } from "jarvis-core";

/** A note or folder, as Obsidian names it (`TAbstractFile.path`). */
export interface VaultItem {
  path: string;
  folder: boolean;
}

/**
 * The path to put in the tray for `item`, or why there is none.
 *
 * @param vaultRoot From the core's state.
 * @param item The note or folder.
 */
export function attachment(vaultRoot: string | null, item: VaultItem): { path: string } | { problem: string } {
  if (!vaultRoot) {
    return { problem: "The bridge doesn't know where this vault is. Set BRIDGE_VAULT_ROOT in its .env." };
  }
  const path = vaultPath(vaultRoot, item.path, { folder: item.folder });
  return path === null ? { problem: `Can't attach "${item.path}".` } : { path };
}

/** How a note reaches the agent, or why it cannot. */
export type NoteRoute =
  /** Send this path; the agent reads the live file. */
  | { kind: "path"; path: string }
  /** Send the bytes; the agent gets a copy. */
  | { kind: "upload" }
  /** It is in the tray already. */
  | { kind: "already" }
  | { problem: string };

/** What `noteRoute` needs of the core's state. */
export type RouteState = Pick<State, "vaultRoot" | "trayFiles" | "capabilities">;

/**
 * How `item` should travel to the agent.
 *
 * @param state From the core.
 * @param item The note or folder.
 */
export function noteRoute(state: RouteState, item: VaultItem): NoteRoute {
  if (state.vaultRoot) {
    const result = attachment(state.vaultRoot, item);
    if ("problem" in result) return result;
    return state.trayFiles.includes(result.path) ? { kind: "already" } : { kind: "path", path: result.path };
  }
  // A folder has no bytes to send: the Files tab's path route is the only way
  // to attach one, and that needs the bridge to know where the vault is.
  if (item.folder) {
    return {
      problem: "A folder can only go with a turn when the bridge knows where this vault is. Set BRIDGE_VAULT_ROOT in its .env.",
    };
  }
  if (!state.capabilities.attachments) {
    return {
      problem: "This bridge has no copy of your vault and takes no attachments. Set BRIDGE_VAULT_ROOT, or BRIDGE_ATTACHMENT_ROOT, in its .env.",
    };
  }
  return { kind: "upload" };
}

/** A chip's name is cut to this many characters, so its remove button stays on a phone's screen. */
export const MAX_NAME_CHARS = 32;
/** What a cut name keeps of its end: enough for "…_ceremony.md". */
const NAME_TAIL_CHARS = 12;

/**
 * What a chip says for `path`: its name, and a folder's trailing slash
 * (`web/context_view.js`, `pathLabel`). A long name loses its middle, keeping
 * how it starts and ends; the chip's tooltip has the whole path.
 */
export function fileName(path: string): string {
  const folder = path.endsWith("/");
  const whole = path.replace(/\/+$/, "").split("/").pop() ?? path;
  const name = whole.length > MAX_NAME_CHARS ? `${whole.slice(0, MAX_NAME_CHARS - NAME_TAIL_CHARS - 1)}…${whole.slice(-NAME_TAIL_CHARS)}` : whole;
  return folder ? `${name}/` : name;
}

/** The open note, offered for the next turn: what the button says and the path it adds. */
export interface NoteOffer {
  label: string;
  path: string;
}

/**
 * The open note as an offer for the tray, or null when there is nothing to
 * offer: no note open, not connected, no vault on the bridge, the note already
 * in the tray, or the tray full.
 *
 * @param state From the core.
 * @param open The note open in the editor.
 */
export function noteOffer(
  state: Pick<State, "ready" | "vaultRoot" | "trayFiles">,
  open: VaultItem | null,
): NoteOffer | null {
  if (open === null || !state.ready || state.trayFiles.length >= MAX_TRAY_FILES) return null;
  const result = attachment(state.vaultRoot, open);
  if ("problem" in result || state.trayFiles.includes(result.path)) return null;
  return { label: `Add ${fileName(result.path)}`, path: result.path };
}

/** Where the user came in by, for the log. */
export type AttachSource = "offer" | "command" | "menu" | "share" | "quote";

/**
 * A note's journey as `web.host.note.attached`'s fields.
 *
 * `web/core` logs `web.ui.note.toggled` with the tray's size. It cannot see
 * which route the note took, where the user came in by, or that the note was
 * refused — and a refusal is a sentence about a vault path, so only the fact
 * of it travels.
 *
 * @param action Where the user came in by.
 * @param route What `noteRoute` decided, or null if the panel was not
 *   connected yet and there was nothing to decide with.
 */
export function attachFields(
  action: AttachSource,
  route: NoteRoute | null,
): { action: AttachSource; mode: string; outcome: string } {
  if (route === null) return { action, mode: "none", outcome: "not_ready" };
  if ("problem" in route) return { action, mode: "none", outcome: "refused" };
  if (route.kind === "already") return { action, mode: "path", outcome: "already" };
  return { action, mode: route.kind, outcome: "ok" };
}
