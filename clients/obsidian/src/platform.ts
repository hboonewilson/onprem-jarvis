/**
 * The client core's platform, inside Obsidian.
 *
 * Obsidian is a browser (Electron on desktop, a Capacitor web view on mobile),
 * so `browserPlatform` serves for nearly everything. HTTP is the exception:
 * the page is not served by the bridge, so `fetch` would be cross-origin and
 * the bridge sends no CORS headers. Obsidian's `requestUrl` is not bound by
 * CORS, so the history API goes through it instead.
 *
 * Storage (volume, mic mute, the last reply heard) is Obsidian's per-vault
 * local storage, so a restart does not offer a reply already heard again.
 */

import { type App, Platform as obsidian, apiVersion, requestUrl } from "obsidian";
import { browserPlatform, type FetchResult, type Platform, type PlatformStorage } from "jarvis-core";

import manifest from "../manifest.json";

/**
 * Which client is talking, as `hello` carries it (protocol v12).
 *
 * `core.d.ts` types the core as this plug-in uses it, and host facts belong
 * in this file, so the member is declared here rather than there. Move it
 * into `core.d.ts` if another shell file ever needs it.
 */
declare module "jarvis-core" {
  export interface Platform {
    identity?: {
      client: string;
      client_version?: string;
      host?: string;
      os?: string;
    };
  }
}

/**
 * `browserPlatform(win)` with HTTP through `requestUrl` and the vault's storage.
 *
 * @param win The window the plug-in's view lives in.
 * @param app The Obsidian app, for its per-vault local storage.
 */
export function obsidianPlatform(win: Window, app: App): Platform {
  const browser = browserPlatform(win);
  return { ...browser, fetch: viaRequestUrl, storage: vaultStorage(app), identity: identity(browser) };
}

/**
 * What the bridge log calls this client, from Obsidian's own API.
 *
 * Four short values, sent once per connection, so every `bridge.client.*`
 * line of that connection can be stamped with them: on 2026-11-29 a capture
 * fault hit this client and not the web page, and the log could not tell them
 * apart (`docs/plans/active/plan-client-diagnostics.md`, slice 4).
 *
 * The platform comes from the core's reading of the agent string, which gives
 * a major version (`ios/26`); Obsidian's own flags are the fallback, because
 * they name the platform but not its version. **Nothing here may identify the
 * person**: no agent string passed through, no device name, no vault name.
 *
 * @param browser What the core's `browserPlatform` reported for this host.
 */
function identity(browser: Platform): Platform["identity"] {
  return {
    client: "obsidian",
    client_version: manifest.version,
    host: `obsidian/${apiVersion}`,
    os: browser.identity?.os ?? obsidianOs(),
  };
}

/** The platform Obsidian says it is, with no version: better than nothing. */
function obsidianOs(): string | undefined {
  if (obsidian.isIosApp) return "ios";
  if (obsidian.isAndroidApp) return "android";
  if (obsidian.isMacOS) return "macos";
  if (obsidian.isWin) return "windows";
  if (obsidian.isLinux) return "linux";
  return undefined;
}

function vaultStorage(app: App): PlatformStorage {
  return {
    getItem: (key) => {
      const value: unknown = app.loadLocalStorage(key);
      return typeof value === "string" ? value : null;
    },
    setItem: (key, value) => app.saveLocalStorage(key, value),
  };
}

async function viaRequestUrl(url: string): Promise<FetchResult> {
  // `throw: false` hands back error statuses rather than throwing, as fetch does.
  const response = await requestUrl({ url, method: "GET", throw: false });
  return {
    ok: response.status >= 200 && response.status < 300,
    status: response.status,
    json: async () => response.json as unknown,
  };
}
