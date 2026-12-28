/**
 * A file shared into the vault from outside Obsidian, named by an
 * `obsidian://` link (docs/plans/completed/plan-attachments.md).
 *
 * **An Obsidian plug-in cannot be an iOS share target.** The share sheet
 * lists app extensions, which live in the host app's own binary, so only
 * Obsidian itself could offer one. What a plug-in can do is answer a URL, and
 * iOS Shortcuts can both receive a share and open a URL. So the share sheet
 * route is: Shortcut saves the file into the vault, then opens
 * `obsidian://onprem-jarvis-attach?vault=…&folder=Attachments`, and this
 * decides which file that means.
 *
 * `folder` rather than `file` is what keeps the Shortcut to two actions: it
 * means "the newest file in there", so the Shortcut never has to put the
 * file's own name into the URL.
 *
 * The link arrives from outside Obsidian and is not trusted: a vault path is
 * relative and cannot climb out of the vault.
 */

/**
 * The `obsidian://` action this answers.
 *
 * Namespaced by the plug-in's id, because the action is global to Obsidian:
 * a plain `attach` would collide with any other plug-in that wanted it.
 */
export const SHARE_ACTION = "onprem-jarvis-attach";

/** The parameters an attach link may carry. */
export interface ShareParams {
  /** A vault-relative path to attach. */
  file?: string;
  /** A vault folder whose newest file to attach; `/` for the vault root. */
  folder?: string;
}

/** What `shareRequest` needs of the vault. */
export interface VaultFiles {
  /** Every file's vault-relative path. */
  files: readonly string[];
  /** When `path` was last written, in milliseconds. */
  modified: (path: string) => number;
}

/** The note to attach, or why there is none. */
export type ShareResult = { path: string } | { problem: string };

/**
 * Which file an attach link names.
 *
 * @param params The link's query parameters.
 * @param vault The vault's files.
 */
export function shareRequest(params: ShareParams, vault: VaultFiles): ShareResult {
  const file = params.file?.trim();
  if (file) {
    if (!insideVault(file)) return { problem: `"${file}" is not a path inside this vault.` };
    return vault.files.includes(file) ? { path: file } : { problem: `This vault has no "${file}".` };
  }
  const folder = params.folder?.trim();
  if (!folder) {
    return { problem: "That link named no file: it needs a file= or a folder= parameter." };
  }
  return newest(folder, vault);
}

/** The newest file directly inside `folder`, or why there is none. */
function newest(folder: string, vault: VaultFiles): ShareResult {
  const prefix = folder === "/" ? "" : `${folder.replace(/\/+$/, "")}/`;
  if (prefix && !insideVault(prefix)) {
    return { problem: `"${folder}" is not a folder inside this vault.` };
  }
  // Directly inside: a file in a sub-folder was not what the share saved.
  const inside = vault.files.filter((path) => path.startsWith(prefix) && !path.slice(prefix.length).includes("/"));
  if (inside.length === 0) return { problem: `There are no files in "${folder}" to attach.` };
  const pick = inside.reduce((best, path) => (vault.modified(path) > vault.modified(best) ? path : best));
  return { path: pick };
}

/** Whether `path` stays inside the vault: relative, and never climbing out. */
function insideVault(path: string): boolean {
  if (path.startsWith("/")) return false;
  return !path.split("/").includes("..");
}
