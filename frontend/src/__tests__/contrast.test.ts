import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = resolve(__dirname, "..");
const read = (rel: string) => readFileSync(resolve(SRC, rel), "utf8");

// ---------------------------------------------------------------------------
// Token parsing and WCAG maths
// ---------------------------------------------------------------------------

type Rgb = [number, number, number];

/** Custom properties declared in the first :root block of style.css. */
function rootTokens(css: string): Map<string, string> {
  const start = css.indexOf(":root");
  const end = css.indexOf("\n}", start);
  const block = css.slice(start, end);
  const tokens = new Map<string, string>();
  for (const m of block.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)) tokens.set(m[1], m[2].trim());
  return tokens;
}

/** Follow `var(--x)` aliases until a literal value remains. */
function resolveValue(tokens: Map<string, string>, name: string): string {
  let value = tokens.get(name);
  if (value === undefined) throw new Error(`Token --${name} not found`);
  for (let i = 0; i < 10; i += 1) {
    const alias = /^var\(--([\w-]+)\)$/.exec(value);
    if (!alias) return value;
    const next = tokens.get(alias[1]);
    if (next === undefined) throw new Error(`Token --${alias[1]} not found`);
    value = next;
  }
  throw new Error(`Token --${name} has a circular alias`);
}

/** Parse #rrggbb or rgba(r, g, b, a); composite any alpha over `under`. */
function toRgb(value: string, under: Rgb | null): Rgb {
  const hex = /^#([0-9a-f]{6})$/i.exec(value);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  const fn = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)$/.exec(value);
  if (!fn) throw new Error(`Unsupported colour: ${value}`);
  const [r, g, b] = [Number(fn[1]), Number(fn[2]), Number(fn[3])];
  const a = fn[4] === undefined ? 1 : Number(fn[4]);
  if (a < 1 && under === null) throw new Error(`Translucent colour needs a backdrop: ${value}`);
  const base = under ?? [0, 0, 0];
  return [r, g, b].map((c, i) => Math.round(c * a + base[i] * (1 - a))) as Rgb;
}

function luminance([r, g, b]: Rgb): number {
  const [R, G, B] = [r, g, b].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * R + 0.7152 * G + 0.0722 * B;
}

function contrast(a: Rgb, b: Rgb): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const tokens = rootTokens(read("style.css"));
const BG = toRgb("#0D0B14", null);

/** Card and panel surfaces that text can sit on. Translucent ones are composited over --bg. */
const SURFACES = ["surface", "surface-solid", "surface-2", "surface-hover", "inset"];
/** Secondary text and the colours used for small text on dark surfaces. */
const TEXT_TOKENS = ["text", "text-muted", "text-strong", "accent", "accent-3", "ok", "warn", "danger"];

describe("contrast helpers", () => {
  it("--bg token is the brand obsidian #0D0B14", () => {
    expect(resolveValue(tokens, "bg").toLowerCase()).toBe("#0d0b14");
  });

  it("computes the WCAG extremes", () => {
    expect(contrast([255, 255, 255], [0, 0, 0])).toBeCloseTo(21, 5);
    expect(contrast([10, 20, 30], [10, 20, 30])).toBeCloseTo(1, 5);
  });
});

describe("Phase 8 contrast", () => {
  // Feature: necrocommit, Property 24: contrast threshold
  // Validates: Requirements 43.2, 43.5
  it.each(TEXT_TOKENS)("--%s is at least 4.5:1 against #0D0B14", (name) => {
    const colour = toRgb(resolveValue(tokens, name), BG);
    expect(contrast(colour, BG)).toBeGreaterThanOrEqual(4.5);
  });

  // Feature: necrocommit, Property 24: contrast threshold
  // Validates: Requirements 43.2, 43.5
  it.each(TEXT_TOKENS.flatMap((t) => SURFACES.map((s) => [t, s] as const)))(
    "--%s is at least 4.5:1 on --%s",
    (text, surface) => {
      const under = toRgb(resolveValue(tokens, surface), BG);
      const colour = toRgb(resolveValue(tokens, text), under);
      expect(contrast(colour, under)).toBeGreaterThanOrEqual(4.5);
    },
  );
});
