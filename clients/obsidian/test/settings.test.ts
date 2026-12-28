// The bridge URL, checked before the panel tries it (slice 6).
import assert from "node:assert/strict";
import { test } from "node:test";

import { bridgeUrlProblem } from "../src/settings.ts";

const urls = [
  { description: "an https address", url: "https://bridge.example.ts.net", problem: null },
  { description: "a local http address", url: "http://localhost:8765", problem: null },
  { description: "nothing", url: "", problem: "Set the bridge URL in Settings → Jarvis." },
  { description: "a bare host", url: "bridge.example.ts.net", problem: "The bridge URL should look like https://bridge.your-tailnet.ts.net" },
  { description: "a websocket address", url: "wss://bridge.example.ts.net", problem: "The bridge URL should start with https://" },
];

for (const c of urls) {
  test(`the bridge URL check takes ${c.description}`, () => {
    assert.equal(bridgeUrlProblem(c.url), c.problem);
  });
}
