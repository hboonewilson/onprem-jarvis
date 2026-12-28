/**
 * Publish the plug-in as a GitHub pre-release, for BRAT to install.
 *
 *   npm run release            # only if something the plug-in bundles changed
 *   npm run release -- --force # even if nothing did
 *
 * It picks the next version itself (version.ts), runs the full check suite
 * (scripts/check.sh) and the e2e tests in real Obsidian (`npm run e2e`),
 * commits the bumped manifest.json, pushes the branch, builds and creates
 * the release. BRAT, set to auto-update at startup, then
 * installs it the next time Obsidian opens.
 */

import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { nextVersion } from "./version.ts";

const here = join(import.meta.dirname, "..");
const root = run("git", ["rev-parse", "--show-toplevel"]);
const manifestPath = join(here, "manifest.json");

function run(command: string, args: string[], options: { show?: boolean; cwd?: string } = {}): string {
  const output = execFileSync(command, args, {
    cwd: options.cwd ?? here,
    encoding: "utf8",
    stdio: options.show ? "inherit" : ["ignore", "pipe", "inherit"],
  });
  return (output ?? "").trim();
}

function succeeds(command: string, args: string[], cwd = here): boolean {
  try {
    execFileSync(command, args, { cwd, stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

function stop(message: string, code = 1): never {
  console.error(message);
  process.exit(code);
}

if (!succeeds("git", ["diff", "--quiet", "HEAD"])) stop("Commit your changes first, so the release matches a commit.");

const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
const tags = run("gh", ["release", "list", "--limit", "200", "--json", "tagName", "--jq", ".[].tagName"]).split("\n").filter(Boolean);
const released = tags.includes(manifest.version) ? manifest.version : null;
run("git", ["fetch", "--quiet", "--tags"]);
const unchanged = released && succeeds("git", ["diff", "--quiet", released, "HEAD", "--", "clients/obsidian", "web/core", "web/past_view.js"], root);
if (unchanged && !process.argv.includes("--force")) stop(`Nothing the plug-in bundles changed since ${released}.`, 0);

run(join(root, "scripts/check.sh"), [], { show: true });
run("npm", ["run", "--silent", "e2e"], { show: true });

const version = nextVersion(tags, manifest.version);
writeFileSync(manifestPath, `${JSON.stringify({ ...manifest, version }, null, 2)}\n`);
run("git", ["commit", "--quiet", "-m", `Obsidian plug-in ${version}`, "--", manifestPath]);
// The pre-push hook would only repeat the checks just run.
run("git", ["push", "--quiet", "--no-verify", "origin", "HEAD"], { show: true });
run("npm", ["run", "--silent", "package"], { show: true });

const commit = run("git", ["rev-parse", "HEAD"]);
const assets = ["main.js", "manifest.json", "styles.css"];
run("gh", ["release", "create", version, ...assets, "--prerelease", "--target", commit,
  "--title", `Obsidian plug-in ${version}`,
  "--notes", `onprem-jarvis for Obsidian ${version}, for BRAT. Install: clients/obsidian/README.md.`],
  { show: true, cwd: join(here, "dist/onprem-jarvis-voice") });
console.log(`Released ${version}.`);
