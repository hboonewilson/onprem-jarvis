/**
 * The phone check against the live bridge's log (phone.ts).
 *
 *   npm run phone -- --steps          # what to do on the phone
 *   npm run phone -- --since 30m      # what the log proves; default 1h
 *
 * Exits 1 if any check is unproved. JARVIS_BRIDGE_CONTAINER names the
 * bridge's container (default bridge-bridge-1).
 */

import { execFileSync } from "node:child_process";
import { parseArgs } from "node:util";

import { PHONE_CHECKS, parseLog, phoneReport, renderReport } from "./phone.ts";

const { values } = parseArgs({ options: { since: { type: "string", default: "1h" }, steps: { type: "boolean", default: false } } });

if (values.steps) {
  PHONE_CHECKS.forEach((check, i) => console.log(`${i + 1}. ${check.step}`));
  process.exit(0);
}

const container = process.env.JARVIS_BRIDGE_CONTAINER ?? "bridge-bridge-1";
// The bridge logs to stderr; take both.
const log = execFileSync("sh", ["-c", `docker logs --since "$1" "$2" 2>&1`, "sh", values.since, container], {
  encoding: "utf8",
  maxBuffer: 64 * 1024 * 1024,
});
const report = phoneReport(parseLog(log.split("\n")), PHONE_CHECKS);
console.log(`Phone check, bridge log for the last ${values.since}:\n`);
console.log(renderReport(report));
process.exit(report.results.every((r) => r.passed) ? 0 : 1);
