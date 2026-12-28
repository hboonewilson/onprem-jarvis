// Selected text, quoted into a typed question (slice 5).
import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_QUOTE_CHARS, quoteOf, quotePreview, withQuote } from "../src/quote.ts";

test("the question comes first, then the passage as a Markdown quote", () => {
  const quote = quoteOf("  Ship slice 5.\n\nThen slice 6.  ", "Plan.md")!;

  assert.equal(
    withQuote("What's left?", quote),
    "What's left?\n\nAbout this passage from Plan.md:\n> Ship slice 5.\n>\n> Then slice 6.",
  );
});

test("a selection of only whitespace is no quote", () => {
  assert.equal(quoteOf(" \n\t", "Plan.md"), null);
});

test("a long selection is cut, and says so", () => {
  const quote = quoteOf("a".repeat(MAX_QUOTE_CHARS + 50), "Plan.md")!;

  assert.equal(quote.text.length, MAX_QUOTE_CHARS + 1);
  assert.ok(quote.text.endsWith("…"));
});

const previews = [
  { description: "a short line whole", text: "Ship slice 5.", shown: "“Ship slice 5.” from Plan.md" },
  { description: "more lines with a trailing ellipsis", text: "Ship slice 5.\nThen 6.", shown: "“Ship slice 5. …” from Plan.md" },
  { description: "a long line cut", text: `${"word ".repeat(30)}`, shown: `“${"word ".repeat(16).trimEnd()}…” from Plan.md` },
];

for (const c of previews) {
  test(`the panel previews ${c.description}`, () => {
    assert.equal(quotePreview(quoteOf(c.text, "Plan.md")!), c.shown);
  });
}
