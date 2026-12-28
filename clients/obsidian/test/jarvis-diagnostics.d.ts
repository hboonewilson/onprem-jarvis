/**
 * `web/core/diagnostics.js`, for the test that checks every host event
 * survives shipping. esbuild aliases `jarvis-diagnostics` to the real module
 * (`package.json`, `test:build`); only tests import it, so it is declared
 * here rather than beside the core's own types in `src/core.d.ts`.
 */

declare module "jarvis-diagnostics" {
  /** The field names the bridge keeps; anything else is dropped silently. */
  export const SHIPPED_FIELDS: Set<string>;

  /** The frame a local log line becomes, or null to keep it local. */
  export function toClientLog(
    level: string,
    event: string,
    fields?: Record<string, string | number | boolean>,
  ): { turn: string | null; payload: { event: string; level: string; fields: Record<string, unknown> } } | null;
}
