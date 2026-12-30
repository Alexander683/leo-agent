import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { Box, Text, renderToString } from "ink";

import { makeTranslator } from "../dist/i18n.mjs";
import {
  buildWelcomeLines,
  displayWidth,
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

const WIDE_CATALOG = {
  language: "ja",
  fallback: "ja",
  languages: ["ja"],
  strings: {
    "ink.welcome.intro":
      "LEO — シェル・ファイル・ワークフローのための個人エージェント 🚀",
    "ink.welcome.try": "たとえば次のように聞いてみてください：",
    "ink.welcome.example.1": "  • このリポジトリの最近の変更を要約して",
    "ink.welcome.example.2": "  • ディスク容量を使っている場所を探して",
    "ink.welcome.example.3": "  • 毎日のチェックイン予定を作成して",
    "ink.welcome.hints": "/help コマンド一覧 · Ctrl+O モデル選択",
  },
};

/** Render welcome lines through Ink exactly as App does and return output lines. */
function renderWelcome(lines, width) {
  const tree = React.createElement(
    Box,
    { flexDirection: "column", width },
    lines.map((line) =>
      React.createElement(
        Text,
        { key: line.id, wrap: line.truncate ? "truncate-end" : "wrap" },
        line.text,
      ),
    ),
  );
  const output = renderToString(tree, { columns: width });
  return output === "" ? [] : output.split("\n");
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

test("displayWidth measures terminal cells for ASCII, CJK, emoji, and combining marks", () => {
  assert.equal(displayWidth("LEO"), 3);
  assert.equal(displayWidth("日本語"), 6);
  assert.equal(displayWidth("🚀"), 2);
  assert.equal(displayWidth("🇫🇷"), 2);
  assert.equal(displayWidth("e\u0301"), 1);
  assert.equal(displayWidth("LEO — 個人 🚀"), 13);
});

test("buildWelcomeLines includes intro, examples, /help, and Ctrl+O at standard and 60-col widths", () => {
  const tr = makeTranslator(SAMPLE_CATALOG);
  for (const [width, height] of [
    [100, 20],
    [60, 10],
  ]) {
    const lines = buildWelcomeLines(tr, width, height);
    const rendered = renderWelcome(lines, width);
    const joined = rendered.join("\n");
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
      rendered.length <= height,
      `Ink rendered ${rendered.length} rows > budget ${height} at ${width}x${height}`,
    );
  }
});

test("buildWelcomeLines compacts cleanly in real Ink rendering on narrow and short terminals", () => {
  const tr = makeTranslator(SAMPLE_CATALOG);
  for (const [width, height] of [
    [60, 6],
    [60, 4],
    [60, 3],
    [40, 4],
    [30, 3],
    [20, 12],
    [20, 6],
    [20, 4],
    [20, 2],
    [20, 1],
  ]) {
    const lines = buildWelcomeLines(tr, width, height);
    const rendered = renderWelcome(lines, width);
    assert.ok(rendered.length >= 1, `expected at least one row at ${width}x${height}`);
    assert.ok(
      rendered.length <= height,
      `Ink rendered ${rendered.length} rows > budget ${height} at ${width}x${height}`,
    );
    for (const line of lines) {
      if (line.truncate) {
        assert.ok(
          displayWidth(line.text) <= width,
          `truncated line wider than ${width} cells`,
        );
      }
    }
  }
  assert.deepEqual(buildWelcomeLines(tr, 0, 10), []);
  assert.deepEqual(buildWelcomeLines(tr, 60, 0), []);
});

test("Ink render snapshot at 20 columns matches reserved row budget", () => {
  const tr = makeTranslator(SAMPLE_CATALOG);
  const lines = buildWelcomeLines(tr, 20, 12);
  const rendered = renderWelcome(lines, 20);
  assert.equal(rendered.length, 12);
  assert.deepEqual(rendered, [
    "LEO — personal agent",
    " for your shell,",
    "files, and",
    "workflows.",
    "",
    "Try asking:",
    "  • Summarize the",
    "recent git changes",
    "in this repo",
    "/help for commands ·",
    " Ctrl+O to pick a",
    "model",
  ]);
});

test("wide-character catalogs wrap and truncate within reserved Ink rows", () => {
  const tr = makeTranslator(WIDE_CATALOG);
  for (const [width, height] of [
    [20, 12],
    [20, 8],
    [20, 6],
    [20, 4],
    [20, 2],
    [20, 1],
    [21, 10],
    [30, 8],
    [40, 8],
  ]) {
    const lines = buildWelcomeLines(tr, width, height);
    const rendered = renderWelcome(lines, width);
    assert.ok(
      rendered.length <= height,
      `wide catalog overflowed at ${width}x${height}: Ink rendered ${rendered.length} rows`,
    );
    const estimated = lines.reduce(
      (sum, line) => sum + (line.truncate ? 1 : wrappedRows(line.text, width)),
      0,
    );
    assert.equal(
      rendered.length,
      estimated,
      `wrappedRows drifted from Ink at ${width}x${height}`,
    );
    for (const line of lines) {
      if (line.truncate) {
        assert.ok(
          displayWidth(line.text) <= width,
          `truncated wide line exceeded ${width} cells: ${line.text}`,
        );
        // Never leave unpaired UTF-16 surrogates after truncation.
        assert.equal(line.text.isWellFormed(), true);
      }
    }
  }
});

test("buildWelcomeLines preserves key-fallback behavior when catalog is missing", () => {
  const tr = makeTranslator(undefined);
  const lines = buildWelcomeLines(tr, 80, 12);
  const joined = renderWelcome(lines, 80).join("\n");
  assert.ok(joined.includes("ink.welcome.intro"));
  assert.ok(joined.includes("ink.welcome.example.1"));
  assert.ok(joined.includes("ink.welcome.hints"));
});
