// Theming (slice 6): the panel takes every colour from Obsidian's theme
// variables, so it follows light, dark and community themes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const css = readFileSync(new URL("../styles.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const COLOR_PROPERTY = /^\s*(color|background(-color)?|border(-\w+)*|outline(-color)?|fill|stroke|box-shadow)\s*:\s*([^;]+);/gm;
const LITERAL = /#[0-9a-f]{3,8}\b|\b(rgba?|hsla?)\(|\b(white|black|red|green|blue|gray|grey)\b/i;

test("styles.css colours come only from theme variables", () => {
  const literal = [...css.matchAll(COLOR_PROPERTY)].map((m) => m[0].trim()).filter((rule) => LITERAL.test(rule.replace(/var\(--[\w-]+\)/g, "")));

  assert.deepEqual(literal, []);
});
