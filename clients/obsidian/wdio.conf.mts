/**
 * End-to-end tests in real Obsidian (wdio-obsidian-service), against the stub
 * bridge. Run with `npm run e2e`, which builds main.js and provides a virtual
 * display (scripts/e2e.sh). Each spec runs twice: the desktop layout and the
 * phone layout (`emulateMobile`).
 *
 * OBSIDIAN_VERSIONS picks versions, e.g. "earliest/earliest latest/latest";
 * the default is the latest release.
 */

import { spawn, type ChildProcess } from "node:child_process";
import * as path from "node:path";
import { env } from "node:process";

import { parseObsidianVersions } from "wdio-obsidian-service";

import { STUB_PORT, STUB_VAULT_ROOT } from "./e2e/stub.ts";

const cacheDir = path.resolve(".obsidian-cache");
const versions = await parseObsidianVersions(env.OBSIDIAN_VERSIONS ?? "latest/latest", { cacheDir });
const obsidian = (appVersion: string, installerVersion: string, mobile: boolean): WebdriverIO.Capabilities => ({
  browserName: "obsidian",
  "wdio:obsidianOptions": { appVersion, installerVersion, plugins: ["."], vault: "e2e/vault", emulateMobile: mobile },
  ...(mobile ? { "goog:chromeOptions": { mobileEmulation: { deviceMetrics: { width: 390, height: 844 } } } } : {}),
});

const STUB_SERVER = path.resolve("../../tests/unit/web/stub/server.mjs");
let stub: ChildProcess | undefined;

export const config: WebdriverIO.Config = {
  runner: "local",
  framework: "mocha",
  specs: ["./e2e/specs/**/*.e2e.ts"],
  // One at a time: the runs share the stub's history, and one's new session
  // would move the other's turns.
  maxInstances: Number(env.WDIO_MAX_INSTANCES || 1),
  capabilities: versions.flatMap(([app, installer]) => [obsidian(app, installer, false), obsidian(app, installer, true)]),
  services: ["obsidian"],
  reporters: ["obsidian"],
  mochaOpts: { ui: "bdd", timeout: 60_000 },
  waitforInterval: 100,
  waitforTimeout: 10_000,
  logLevel: "warn",
  cacheDir,
  injectGlobals: false,
  // The stub bridge, as its own process: the web page's tests share it. Not
  // under wdio's TypeScript loader (NODE_OPTIONS), which breaks its imports.
  async onPrepare() {
    const args = [STUB_SERVER, "--port", String(STUB_PORT), "--step-ms", "20", "--vault-root", STUB_VAULT_ROOT];
    stub = spawn(process.execPath, args, { stdio: ["ignore", "pipe", "inherit"], env: { ...env, NODE_OPTIONS: "" } });
    await new Promise<void>((resolve, reject) => {
      stub!.once("exit", (code) => reject(new Error(`The stub bridge exited (${code}) before listening.`)));
      stub!.stdout!.on("data", (chunk) => {
        if (String(chunk).includes("stub.server.listening")) resolve();
      });
    });
  },
  onComplete() {
    stub?.kill();
  },
};
