// The client core's boundary: it imports only itself, and reaches the host
// only through what a shell passes in, so any shell can run it.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const CORE = fileURLToPath(new URL("../../../../web/core/", import.meta.url));
/**
 * Host globals a shell must inject. A member access (`win.navigator`), an
 * object key (`fetch:`) and a destructured name (`{ fetch, log }`, an injected
 * dependency called after the global it stands for) are fine.
 */
const HOST_GLOBALS = /(?<![.\w]|[{,]\s*)(window|document|location|navigator|sessionStorage|localStorage|fetch|WebSocket|MediaRecorder|Audio|AudioContext|setTimeout|setInterval|requestAnimationFrame|performance)\b(?!\s*:)/;

async function coreSources() {
  const names = (await readdir(CORE)).filter((name) => name.endsWith(".js"));
  return Promise.all(names.map(async (name) => ({ name, text: await readFile(join(CORE, name), "utf8") })));
}

/** The code without comments or string contents, so prose and messages don't count. */
function codeOf(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "")
    .replace(/(["'`])(?:\\.|(?!\1)[^\\])*\1/g, '""');
}

test("core_importsOnlyItsOwnModules", async () => {
  for (const { name, text } of await coreSources()) {
    for (const [, specifier] of text.matchAll(/^\s*(?:import|export)\s[^;]*?from\s+"([^"]+)"/gm)) {
      assert.match(specifier, /^\.\/[a-z_]+\.js$/, `${name} imports ${specifier}`);
    }
  }
});

test("core_touchesNoHostGlobal_onlyWhatAShellInjects", async () => {
  for (const { name, text } of await coreSources()) {
    const lines = codeOf(text).split("\n");
    const found = lines.filter((line) => HOST_GLOBALS.test(line));
    assert.deepEqual(found, [], `${name} uses a host global`);
  }
});
