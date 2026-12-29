import test from "node:test";
import assert from "node:assert/strict";

import {
  bottomOffset,
  isMouseInput,
  isPinned,
  scrollBy,
  scrollbar,
  sliceLines,
  viewport,
  wheelDelta,
} from "../dist/scroll.mjs";

test("viewport clamps to the real range", () => {
  assert.deepEqual(viewport(100, 10, 500), {
    total: 100,
    height: 10,
    maxOffset: 90,
    offset: 90,
  });
  assert.equal(viewport(5, 10, 3).maxOffset, 0);
  assert.equal(viewport(0, 0, 0).height, 1);
  assert.equal(viewport(10, 5, -4).offset, 0);
});

test("page scrolling stops at both ends", () => {
  assert.equal(scrollBy(100, 10, 0, -5), 0);
  assert.equal(scrollBy(100, 10, 0, 10), 10);
  assert.equal(scrollBy(100, 10, 85, 10), 90);
  assert.equal(bottomOffset(100, 10), 90);
  assert.equal(isPinned(100, 10, 90), true);
  assert.equal(isPinned(100, 10, 89), false);
});

test("the scrollbar is absent when everything fits", () => {
  assert.equal(scrollbar(8, 10, 0), null);
});

test("sliceLines windows by summed height, not array index", () => {
  const lines = [
    { id: "a", height: 1 },
    { id: "b", height: 3 },
    { id: "c", height: 1 },
    { id: "d", height: 1 },
    { id: "e", height: 1 },
  ];
  assert.deepEqual(
    sliceLines(lines, 0, 2).map((line) => line.id),
    ["a", "b"],
  );
  assert.deepEqual(
    sliceLines(lines, 2, 3).map((line) => line.id),
    ["b", "c"],
  );
  assert.deepEqual(
    sliceLines(lines, 4, 2).map((line) => line.id),
    ["c", "d"],
  );
  assert.deepEqual(sliceLines(lines, 99, 2), []);
});

test("the thumb grows with the view and travels to the bottom", () => {
  const top = scrollbar(100, 10, 0);
  assert.deepEqual(top, { track: 10, thumbStart: 0, thumbSize: 1 });
  const middle = scrollbar(100, 10, 45);
  assert.equal(middle.thumbSize, 1);
  assert.equal(middle.thumbStart, 5);
  const bottom = scrollbar(100, 10, 90);
  assert.equal(bottom.thumbStart, 9);

  const half = scrollbar(20, 10, 0);
  assert.equal(half.thumbSize, 5);
  assert.equal(scrollbar(20, 10, 10).thumbStart, 5);
});

test("wheelDelta parses SGR wheel up/down with raw or Ink-stripped ESC", () => {
  assert.equal(wheelDelta("\u001b[<64;10;20M"), -3);
  assert.equal(wheelDelta("[<64;10;20M"), -3);
  assert.equal(wheelDelta("\u001b[<65;10;20M"), 3);
  assert.equal(wheelDelta("[<65;10;20M"), 3);
});

test("wheelDelta handles modified wheel buttons (Shift/Meta/Ctrl)", () => {
  assert.equal(wheelDelta("\u001b[<68;1;1M"), -3); // Shift + wheel up
  assert.equal(wheelDelta("\u001b[<72;1;1M"), -3); // Meta + wheel up
  assert.equal(wheelDelta("\u001b[<80;1;1M"), -3); // Ctrl + wheel up
  assert.equal(wheelDelta("\u001b[<69;1;1M"), 3);  // Shift + wheel down
  assert.equal(wheelDelta("\u001b[<81;1;1M"), 3);  // Ctrl + wheel down
  assert.equal(wheelDelta("\u001b[<93;1;1M"), 3);  // Shift+Meta+Ctrl + wheel down
});

test("wheelDelta ignores clicks, drags, releases, horizontal wheel, and malformed input", () => {
  // Clicks, releases, drags, and horizontal wheel are mouse input but produce no vertical scroll.
  for (const seq of [
    "\u001b[<0;10;20M",
    "[<0;10;20m",
    "\u001b[<2;10;20M",
    "\u001b[<32;10;20M",
    "\u001b[<35;10;20M",
    "\u001b[<64;10;20m",
    "\u001b[<66;10;20M",
    "\u001b[<67;10;20M",
  ]) {
    assert.equal(isMouseInput(seq), true, seq);
    assert.equal(wheelDelta(seq), null, seq);
  }
  // Malformed sequences and normal text are neither mouse input nor wheel ticks.
  for (const bad of [
    "",
    "hello",
    "\u001b[A",
    "\u001b[<64;10M",
    "\u001b[<64;10;20",
    "\u001b[<abc;10;20M",
    "x\u001b[<64;10;20M",
    "\u001b[<64;10;20Mx",
  ]) {
    assert.equal(isMouseInput(bad), false, bad);
    assert.equal(wheelDelta(bad), null, bad);
  }
});

test("wheelDelta accumulates concatenated SGR events in one chunk", () => {
  assert.equal(wheelDelta("\u001b[<64;10;20M\u001b[<64;10;20M"), -6);
  assert.equal(wheelDelta("[<65;10;20M\u001b[<65;10;20M\u001b[<65;10;20M"), 9);
  assert.equal(wheelDelta("[<64;10;20M\u001b[<0;10;20M"), -3);
  assert.equal(wheelDelta("\u001b[<64;10;20M\u001b[<65;10;20M"), 0);
});
