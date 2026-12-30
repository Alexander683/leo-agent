import test from "node:test";
import assert from "node:assert/strict";

import { makeTranslator } from "../dist/i18n.mjs";
import {
  buildWelcomeLines,
  shouldShowWelcome,
  wrappedRows,
} from "../dist/welcome.mjs";

const SAMPLE_CATALOG = {
  language: "en",
  fallback: "en",
  languages: ["en"],
  strings: {
    "ink.welcome.intro":
      "LEO — personal agent for your shell, files, and workflows.",
    "ink.welcome.try": "Try asking:",
    "ink.welcome.example.1": "  • Summarize the recent git changes in this repo",
    "ink.welcome.example.2": "  • Find what is using disk space here",
    "ink.welcome.example.3": "  • Draft a daily check-in schedule",
    "ink.welcome.hints": "/help for commands · Ctrl+O to pick a model",
  },
};

function renderedHeight(lines, width) {
  return lines.reduce(
    (sum, line) => sum + (line.truncate ? 1 : wrappedRows(line.text, width)),
    0,
  );
}

test("shouldShowWelcome shows only for fresh idle empty sessions", () => {
  assert.equal(
    shouldShowWelcome({ rowCount: 0, busy: false, conversationId: null }),
    true,
  );
  // Disappears once a row exists.
  assert.equal(
    shouldShowWelcome({ rowCount: 1, busy: false, conversationId: null }),
    false,
  );
  // Disappears while a turn is running.
  assert.equal(
    shouldShowWelcome({ rowCount: 0, busy: true, conversationId: null }),
    false,
  );
  // Never shown when resuming or inside an existing conversation.
  assert.equal(
    shouldShowWelcome({ rowCount: 0, busy: false, conversationId: "conv_123" }),
    false,
  );
  assert.equal(
    shouldShowWelcome({ rowCount: 4, busy: false, conversationId: "conv_123" }),
    false,
  );
});

test("buildWelcomeLines includes intro, examples, /help, and Ctrl+O at standard and 60-col widths", () => {
  const tr = makeTranslator(SAMPLE_CATALOG);
  for (const [width, height] of [
    [100, 20],
    [60, 10],
  ]) {
    const lines = buildWelcomeLines(tr, width, height);
    const joined = lines.map((line) => line.text).join("\n");
    assert.ok(joined.includes("LEO"), `missing intro at ${width}x${height}`);
    assert.ok(
      joined.includes("Summarize the recent git changes"),
      `missing example 1 at ${width}x${height}`,
    );
    assert.ok(
      joined.includes("/help"),
      `missing /help pointer at ${width}x${height}`,
    );
    assert.ok(
      joined.includes("Ctrl+O"),
      `missing model picker key at ${width}x${height}`,
    );
    assert.ok(
      renderedHeight(lines, width) <= height,
      `overflowed height at ${width}x${height}`,
    );
  }
});

test("buildWelcomeLines compacts cleanly on narrow and short terminals without overflowing", () => {
  const tr = makeTranslator(SAMPLE_CATALOG);
  for (const [width, height] of [
    [60, 6],
    [60, 4],
    [60, 3],
    [40, 4],
    [30, 3],
    [20, 2],
    [20, 1],
  ]) {
    const lines = buildWelcomeLines(tr, width, height);
    assert.ok(lines.length >= 1, `expected at least one line at ${width}x${height}`);
    assert.ok(
      renderedHeight(lines, width) <= height,
      `rendered height exceeded ${height} at ${width}x${height}`,
    );
    for (const line of lines) {
      if (line.truncate) {
        assert.ok(line.text.length <= width, `line wider than ${width}`);
      }
    }
  }
  assert.deepEqual(buildWelcomeLines(tr, 0, 10), []);
  assert.deepEqual(buildWelcomeLines(tr, 60, 0), []);
});

test("buildWelcomeLines preserves key-fallback behavior when catalog is missing", () => {
  const tr = makeTranslator(undefined);
  const lines = buildWelcomeLines(tr, 80, 12);
  const joined = lines.map((line) => line.text).join("\n");
  assert.ok(joined.includes("ink.welcome.intro"));
  assert.ok(joined.includes("ink.welcome.example.1"));
  assert.ok(joined.includes("ink.welcome.hints"));
});
