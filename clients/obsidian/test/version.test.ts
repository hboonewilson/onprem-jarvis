// The release picks the next version itself, so nobody edits manifest.json by hand.
import assert from "node:assert/strict";
import { test } from "node:test";

import { nextVersion } from "../scripts/version.ts";

const cases = [
  { description: "bumps the patch of the newest release", tags: ["0.0.3", "0.0.4"], manifest: "0.0.4", next: "0.0.5" },
  { description: "orders numerically, not as text", tags: ["0.0.9", "0.0.10"], manifest: "0.0.10", next: "0.0.11" },
  { description: "a manifest bumped by hand past the releases wins", tags: ["0.0.4"], manifest: "0.1.0", next: "0.1.1" },
  { description: "ignores tags Obsidian could not order", tags: ["0.0.4", "v2", "1.0.0-beta.1"], manifest: "0.0.4", next: "0.0.5" },
  { description: "the first release bumps the manifest's version", tags: [], manifest: "0.0.1", next: "0.0.2" },
];

for (const c of cases) {
  test(`next version: ${c.description}`, () => {
    assert.equal(nextVersion(c.tags, c.manifest), c.next);
  });
}

test("a manifest version Obsidian cannot read is refused", () => {
  assert.throws(() => nextVersion([], "0.1"), /manifest/);
});
