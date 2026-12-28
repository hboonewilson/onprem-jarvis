/**
 * The plug-in's own machinery, logged: a bridge request that failed, and a
 * vault whose local storage threw.
 *
 * Both are Obsidian's APIs, not the browser's (`platform.ts`: the history
 * goes through `requestUrl`, settings through the vault's local storage), and
 * neither reaches the core's log on its own. The core sees a `FetchResult`
 * that is not ok, or a setting that reads back `null`, and cannot say the
 * host was at fault.
 *
 * This wraps the platform rather than building it, so `platform.ts` stays the
 * core's seam and knows nothing about logging.
 */

import type { Platform, PlatformStorage } from "jarvis-core";

import type { HostLog } from "./host_log";

/**
 * `platform` with its bridge requests and its storage logged when they fail.
 *
 * A failed request keeps throwing, or keeps its error status: the core
 * decides what a failure means. A storage fault degrades instead — a read
 * answers `null` and a write is given up — because a vault whose local
 * storage throws must not take the panel with it. The log line is the loud
 * part.
 *
 * @param platform What `obsidianPlatform` built.
 * @param host Where host events go.
 */
export function withHostLogging(platform: Platform, host: HostLog): Platform {
  const storage = platform.storage;
  return {
    ...platform,
    fetch: async (url, init) => {
      const started = platform.now();
      try {
        const result = await platform.fetch(url, init);
        if (!result.ok) {
          host.warn("web.host.request.failed", {
            outcome: "status",
            code: result.status,
            ms: Math.round(platform.now() - started),
          });
        }
        return result;
      } catch (error) {
        host.warn("web.host.request.failed", {
          outcome: "threw",
          code: 0,
          ms: Math.round(platform.now() - started),
          error: errorName(error),
        });
        throw error;
      }
    },
    ...(storage === undefined ? {} : { storage: loggedStorage(storage, host) }),
  };
}

function loggedStorage(storage: PlatformStorage, host: HostLog): PlatformStorage {
  return {
    getItem: (key) => {
      try {
        return storage.getItem(key);
      } catch (error) {
        host.warn("web.host.storage.failed", { action: "read", error: errorName(error) });
        return null;
      }
    },
    setItem: (key, value) => {
      try {
        storage.setItem(key, value);
      } catch (error) {
        host.warn("web.host.storage.failed", { action: "write", error: errorName(error) });
      }
    },
  };
}

/**
 * An error's kind, never its message.
 *
 * A message can name a URL or a vault path; `DOMException.name` and a
 * constructor's name cannot (`web/core/saved.js` logs the same field).
 */
function errorName(error: unknown): string {
  return error instanceof Error ? error.name : typeof error;
}
