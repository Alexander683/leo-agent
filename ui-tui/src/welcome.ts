/**
 * Pure empty-state welcome helpers for the Ink frontend.
 *
 * Kept free of Ink/React imports so `node --test` can verify show/hide rules
 * and narrow/short layout budgeting directly.
 */

import type { Translate } from "./i18n";

export interface WelcomeState {
  rowCount: number;
  busy: boolean;
  conversationId: string | null;
}

export type WelcomeLineKind = "intro" | "label" | "example" | "hints" | "blank";

export interface WelcomeLine {
  id: string;
  kind: WelcomeLineKind;
  text: string;
  truncate?: boolean;
}

/**
 * Show the welcome block only on an idle, empty screen with no active or
 * resumed conversation.
 */
export function shouldShowWelcome(state: WelcomeState): boolean {
  return !state.busy && state.rowCount === 0 && !state.conversationId;
}

const ASCII_PRINTABLE = /^[\u0020-\u007E]*$/;
const VISIBLE_CHAR =
  /[^\p{Default_Ignorable_Code_Point}\p{Control}\p{Format}\p{Nonspacing_Mark}\p{Enclosing_Mark}]/u;
const WIDE_EMOJI =
  /\p{Emoji_Presentation}|(?:\p{Extended_Pictographic}[\uFE0F\u200D])|^\p{Regional_Indicator}{2}$|^[\d#*]\uFE0F?\u20E3$/u;
const GRAPHEME_SEGMENTER = new Intl.Segmenter(undefined, {
  granularity: "grapheme",
});

function isWideCodePoint(cp: number): boolean {
  return (
    (cp >= 0x1100 && cp <= 0x115f) ||
    cp === 0x231a ||
    cp === 0x231b ||
    cp === 0x2329 ||
    cp === 0x232a ||
    (cp >= 0x23e9 && cp <= 0x23ec) ||
    cp === 0x23f0 ||
    cp === 0x23f3 ||
    (cp >= 0x25fd && cp <= 0x25fe) ||
    (cp >= 0x2614 && cp <= 0x2615) ||
    (cp >= 0x2648 && cp <= 0x2653) ||
    cp === 0x267f ||
    cp === 0x2693 ||
    cp === 0x26a1 ||
    (cp >= 0x26aa && cp <= 0x26ab) ||
    (cp >= 0x26bd && cp <= 0x26be) ||
    (cp >= 0x26c4 && cp <= 0x26c5) ||
    cp === 0x26ce ||
    cp === 0x26d4 ||
    cp === 0x26ea ||
    (cp >= 0x26f2 && cp <= 0x26f3) ||
    cp === 0x26f5 ||
    cp === 0x26fa ||
    cp === 0x26fd ||
    (cp >= 0x2e80 && cp <= 0x303e) ||
    (cp >= 0x3041 && cp <= 0x33ff) ||
    (cp >= 0x3400 && cp <= 0x4dbf) ||
    (cp >= 0x4e00 && cp <= 0xa4cf) ||
    (cp >= 0xa960 && cp <= 0xa97f) ||
    (cp >= 0xac00 && cp <= 0xd7a3) ||
    (cp >= 0xf900 && cp <= 0xfaff) ||
    (cp >= 0xfe10 && cp <= 0xfe19) ||
    (cp >= 0xfe30 && cp <= 0xfe6f) ||
    (cp >= 0xff01 && cp <= 0xff60) ||
    (cp >= 0xffe0 && cp <= 0xffe6) ||
    (cp >= 0x1b000 && cp <= 0x1b2ff) ||
    (cp >= 0x1f200 && cp <= 0x1f2ff) ||
    (cp >= 0x20000 && cp <= 0x3fffd)
  );
}

function graphemeWidth(segment: string): number {
  if (segment.length === 1) {
    const code = segment.charCodeAt(0);
    if (code >= 0x20 && code <= 0x7e) return 1;
  }
  const visibleIdx = segment.search(VISIBLE_CHAR);
  if (visibleIdx === -1) return 0;
  if (WIDE_EMOJI.test(segment)) return 2;
  const cp = segment.codePointAt(visibleIdx);
  return cp !== undefined && isWideCodePoint(cp) ? 2 : 1;
}

/** Terminal cell width of `text` (handles CJK wide glyphs, emoji, and marks). */
export function displayWidth(text: string): number {
  if (!text) return 0;
  if (ASCII_PRINTABLE.test(text)) return text.length;
  let width = 0;
  for (const { segment } of GRAPHEME_SEGMENTER.segment(text)) {
    width += graphemeWidth(segment);
  }
  return width;
}

/** Visual rows occupied by one text line when word-wrapped at `width` cells. */
export function wrappedRows(text: string, width: number): number {
  const safeWidth = Math.max(1, width);
  if (!text) return 1;
  const normalized = text.normalize().replaceAll("\r\n", "\n");
  if (normalized.includes("\n")) {
    return normalized
      .split("\n")
      .reduce((sum, line) => sum + wrappedRows(line, safeWidth), 0);
  }
  // Mirror Ink's `wrapText(..., "wrap")` (`wrap-ansi` with `trim: false, hard: true`).
  const words = normalized.split(" ");
  let rows = 1;
  let rowLength = 0;
  for (let index = 0; index < words.length; index += 1) {
    const word = words[index];
    const wordWidth = displayWidth(word);
    if (index !== 0) {
      if (rowLength >= safeWidth) {
        rows += 1;
        rowLength = 0;
      }
      rowLength += 1;
    }
    if (wordWidth > safeWidth) {
      const remaining = safeWidth - rowLength;
      const breaksHere = 1 + Math.floor((wordWidth - remaining - 1) / safeWidth);
      const breaksNext = Math.floor((wordWidth - 1) / safeWidth);
      if (breaksNext < breaksHere) {
        rows += 1;
        rowLength = 0;
      }
      const segments = Array.from(
        GRAPHEME_SEGMENTER.segment(word),
        (entry) => entry.segment,
      );
      for (let i = 0; i < segments.length; i += 1) {
        const w = graphemeWidth(segments[i]);
        if (rowLength + w <= safeWidth) {
          rowLength += w;
        } else {
          rows += 1;
          rowLength = w;
        }
        if (rowLength === safeWidth && i < segments.length - 1) {
          rows += 1;
          rowLength = 0;
        }
      }
      continue;
    }
    if (rowLength + wordWidth > safeWidth && rowLength > 0 && wordWidth > 0) {
      rows += 1;
      rowLength = 0;
    }
    rowLength += wordWidth;
  }
  return rows;
}

function truncateToWidth(text: string, width: number): string {
  if (width <= 0) return "";
  if (displayWidth(text) <= width) return text;
  if (width === 1) return "…";
  const budget = width - 1;
  let out = "";
  let used = 0;
  for (const { segment } of GRAPHEME_SEGMENTER.segment(text)) {
    const w = graphemeWidth(segment);
    if (used + w > budget) break;
    out += segment;
    used += w;
  }
  return `${out}…`;
}

/**
 * Build a compact, width- and height-aware list of welcome lines.
 *
 * Guarantees the total rendered rows fit within `maxHeight` so the empty state
 * never overflows or pushes the composer off-screen on narrow/short terminals.
 */
export function buildWelcomeLines(
  tr: Translate,
  width: number,
  maxHeight: number,
): WelcomeLine[] {
  if (width <= 0 || maxHeight <= 0) return [];

  const introText = tr("ink.welcome.intro");
  const tryText = tr("ink.welcome.try");
  const exampleTexts = [
    tr("ink.welcome.example.1"),
    tr("ink.welcome.example.2"),
    tr("ink.welcome.example.3"),
  ];
  const hintsText = tr("ink.welcome.hints");

  const introRows = wrappedRows(introText, width);
  const hintsRows = wrappedRows(hintsText, width);

  // Extreme narrow/short fallback: clamp to single-line truncated rows so the
  // intro and `/help` / `Ctrl+O` pointer still fit within `maxHeight`.
  if (introRows + hintsRows > maxHeight) {
    if (maxHeight === 1) {
      return [
        {
          id: "welcome-hints",
          kind: "hints",
          text: truncateToWidth(hintsText, width),
          truncate: true,
        },
      ];
    }
    return [
      {
        id: "welcome-intro",
        kind: "intro",
        text: truncateToWidth(introText, width),
        truncate: true,
      },
      {
        id: "welcome-hints",
        kind: "hints",
        text: truncateToWidth(hintsText, width),
        truncate: true,
      },
    ];
  }

  let remaining = maxHeight - introRows - hintsRows;
  const labelRows = wrappedRows(tryText, width);
  const chosenExamples: WelcomeLine[] = [];

  if (remaining > labelRows) {
    let exampleBudget = remaining - labelRows;
    for (let i = 0; i < exampleTexts.length; i += 1) {
      const text = exampleTexts[i];
      const cost = wrappedRows(text, width);
      if (cost <= exampleBudget) {
        chosenExamples.push({
          id: `welcome-example-${i + 1}`,
          kind: "example",
          text,
        });
        exampleBudget -= cost;
      }
    }
    if (chosenExamples.length > 0) {
      remaining = exampleBudget;
    }
  }

  const lines: WelcomeLine[] = [
    { id: "welcome-intro", kind: "intro", text: introText },
  ];

  if (chosenExamples.length > 0) {
    if (remaining >= 1) {
      lines.push({ id: "welcome-gap-1", kind: "blank", text: " " });
      remaining -= 1;
    }
    lines.push({ id: "welcome-try", kind: "label", text: tryText });
    lines.push(...chosenExamples);
  }

  if (remaining >= 1) {
    lines.push({ id: "welcome-gap-2", kind: "blank", text: " " });
  }
  lines.push({ id: "welcome-hints", kind: "hints", text: hintsText });

  return lines;
}
