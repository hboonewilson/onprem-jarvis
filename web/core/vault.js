/**
 * The Obsidian vault, as the agent's machine sees it
 * (docs/plans/active/plan-obsidian-plugin.md, slice 1).
 *
 * The plug-in knows a note by its vault-relative path; the agent opens it by
 * the path on its own machine. The bridge names the vault's folder there in
 * `hello.ack` (`BRIDGE_VAULT_ROOT`, held as `state.vaultRoot`), and
 * `vaultPath` joins the two. The bridge still checks the result against the
 * Files tab's roots before it reaches the agent.
 */

/**
 * The path the agent reads for a vault-relative path, or null.
 *
 * @param {string|null} vaultRoot From `state.vaultRoot`; null when the bridge has no vault.
 * @param {string} relative As Obsidian names it, e.g. `Projects/Jarvis.md`; `/` is the vault itself.
 * @param {{folder?: boolean}} [options] A folder's path ends in `/`, which tells the agent it is a place.
 * @returns {string|null} Null without a vault root, or for a path that is
 *   absolute, empty, or has `.` or `..` parts, any of which could leave the vault.
 */
export function vaultPath(vaultRoot, relative, { folder = false } = {}) {
  if (!vaultRoot) return null;
  const root = vaultRoot.replace(/\/+$/, "");
  if (folder && relative === "/") return `${root}/`;
  const parts = relative.split("/");
  if (parts.some((part) => part === "" || part === "." || part === "..")) return null;
  return `${root}/${parts.join("/")}${folder ? "/" : ""}`;
}
