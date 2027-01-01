import { describe, expect, it } from "vitest";

import css from "./index.css?raw";

const sources = import.meta.glob<string>("./**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true });

function theme(selector: string): Record<string, string> {
  const block = css.slice(css.indexOf(`\n${selector} {`)).split("\n}")[0];
  return Object.fromEntries([...block.matchAll(/--rp-([a-z0-9-]+): (#[0-9a-f]{6,8});/g)].map((m) => [m[1], m[2]]));
}

const light = theme(":root");
const THEMES = { light, dark: { ...light, ...theme(".dark") } };

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Contrast ratio of two colours (WCAG 2). */
function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const pairs = (names: string[], fills: string[]) => names.flatMap((n) => fills.map((f) => [n, f]));

/** Text on the fills it is used on: at least 4.5. */
const TEXT = [
  ...pairs(["ink", "ink2", "muted", "faint"], ["canvas", "panel", "key"]),
  ...pairs(["link", "accent", "good", "warn", "bad", "info"], ["canvas", "panel"]),
  ...pairs(["side-ink", "side-on"], ["side", "side-sel"]),
  ...pairs(["ink", "muted", "link"], ["good-soft", "warn-soft", "bad-soft", "info-soft"]),
  ...["good", "warn", "bad", "info"].map((s) => [`on-${s}-soft`, `${s}-soft`]),
  ["on-accent", "accent"],
  ["on-accent", "accent-strong"],
  ["on-bad", "bad"],
  ["on-bad", "bad-strong"],
  ["on-sel", "sel"],
];

/** Borders of fields and buttons, state dots, marks of charts: at least 3. */
const MARKS = [
  ["ctl", "canvas"],
  ["ctl", "panel"],
  ["off", "panel"],
  ["accent", "soft"],
  ["accent", "panel"],
  ["chart1", "panel"],
  ["chart2", "panel"],
  ["chart3", "panel"],
];

describe.each(Object.entries(THEMES))("contrast, %s theme", (_name, colours) => {
  it.each(TEXT)("text %s on %s", (a, b) => {
    expect(contrast(colours[a], colours[b])).toBeGreaterThanOrEqual(4.5);
  });
  it.each(MARKS)("mark %s on %s", (a, b) => {
    expect(contrast(colours[a], colours[b])).toBeGreaterThanOrEqual(3);
  });
});

it("both themes define every colour, and each has a name for Tailwind", () => {
  const own = Object.keys(theme(".dark"));
  expect(Object.keys(light).filter((n) => n !== "paper" && !n.startsWith("logo-white")).sort()).toEqual(own.sort());
  for (const name of Object.keys(light)) expect(css).toContain(`--color-${name}: var(--rp-${name});`);
});

// Tailwind's own colours, `dark:` variants and colour values: the look comes from index.css only.
const FIXED =
  /(?:bg|text|border|ring|outline|fill|stroke|divide|from|via|to|accent|caret|decoration|shadow|placeholder)-(?:(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d|white\b|black\b|\[#)|\bdark:|["'`]#[0-9a-fA-F]{3,8}["'`]/;

it("no page or component has a fixed colour", () => {
  const files = Object.entries(sources).filter(([f]) => !/\.test\.tsx?$/.test(f));
  expect(files.length).toBeGreaterThan(40);
  const found = files.flatMap(([f, text]) =>
    text.split("\n").flatMap((line, i) => (FIXED.test(line) ? [`${f}:${i + 1}: ${line.trim()}`] : [])),
  );
  expect(found).toEqual([]);
});
