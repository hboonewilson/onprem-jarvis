// The stub bridge's HTTP side: it serves the real page under the real
// Content-Security-Policy, so a browser test sees the policy the bridge sends
// (`CSP` in `src/onprem_jarvis/bridge/server.py`).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { after, test } from "node:test";

import { CSP, DEFAULT_TTS, parseCapabilities, startStub } from "./stub/server.mjs";

const servers = [];

async function serving() {
  const ttsBytes = new Uint8Array(await readFile(DEFAULT_TTS));
  const server = await startStub({ port: 0, ttsBytes, stepMs: 1 });
  servers.push(server);
  return `http://127.0.0.1:${server.address().port}`;
}

after(() => {
  for (const server of servers) server.close();
});

test("page_isServedWithTheBridgesContentSecurityPolicy", async () => {
  const response = await fetch(`${await serving()}/`);

  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-security-policy"), CSP);
});

test("csp_forbidsInlineScriptAndStyle", () => {
  // `default-src 'self'` with no `unsafe-inline` is what costs the page its
  // inline module (`web/boot.js`) and the bars their `style` attributes.
  assert.match(CSP, /default-src 'self'/);
  assert.ok(!CSP.includes("unsafe-inline"), CSP);
});

test("module_isServedAsJavaScriptSoTheBrowserWillRunIt", async () => {
  const response = await fetch(`${await serving()}/boot.js`);

  assert.equal(response.headers.get("content-type"), "text/javascript");
});

test("parseCapabilities_readsTheBackendsDeclarationFromTheFlag", () => {
  assert.deepEqual(parseCapabilities("skills,files"), { skills: true, files: true });
  assert.deepEqual(parseCapabilities("files"), { skills: false, files: true });
  assert.deepEqual(parseCapabilities("none"), { skills: false, files: false });
  assert.deepEqual(parseCapabilities(""), { skills: false, files: false });
});

test("parseCapabilities_withoutTheFlag_leavesTheStubsOwnDefault", () => {
  assert.equal(parseCapabilities(undefined), undefined);
});
