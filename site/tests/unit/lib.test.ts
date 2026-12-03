import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { selectTier, TIER_PARTICLES, type DeviceSignals } from "../../src/lib/tier.ts";
import { planMotion } from "../../src/lib/motion.ts";
import { splitWords, wordOpacity } from "../../src/lib/words.ts";

const RUNS = { numRuns: 100 };

const signals = fc.record({
  hardwareConcurrency: fc.option(fc.integer({ min: 1, max: 64 }), { nil: undefined }),
  deviceMemory: fc.option(fc.constantFrom(0.25, 0.5, 1, 2, 4, 8), { nil: undefined }),
  width: fc.integer({ min: 240, max: 3840 }),
  height: fc.integer({ min: 320, max: 2160 }),
  dpr: fc.double({ min: 0.5, max: 4, noNaN: true }),
  reducedMotion: fc.boolean(),
  webgl: fc.boolean(),
});

describe("selectTier", () => {
  // Feature: necrocommit, Property 54: Device tier respects particle and DPR bounds
  // Validates: Requirements 92.1, 92.2
  it("property: particles and dpr stay in bounds, reduced motion is always static", () => {
    fc.assert(
      fc.property(signals, (s: DeviceSignals) => {
        const t = selectTier(s);
        expect(t.dpr).toBeGreaterThanOrEqual(1);
        expect(t.dpr).toBeLessThanOrEqual(t.tier === "high" && t.renderer === "webgl" ? 2 : 1.5);
        expect(t.particles).toBeGreaterThanOrEqual(800);
        expect(t.particles).toBeLessThanOrEqual(6000);
        if (s.reducedMotion) {
          expect(t.renderer).toBe("static");
          expect(t.pointer).toBe(false);
        } else if (!s.webgl) {
          expect(t.renderer).toBe("canvas2d");
          expect(t.particles).toBeLessThanOrEqual(1400);
        } else {
          expect(t.renderer).toBe("webgl");
          expect(t.particles).toBe(TIER_PARTICLES[t.tier]);
        }
        if (s.width < 768) {
          expect(t.tier).toBe("mobile");
          expect(t.particles).toBeLessThanOrEqual(1200);
        }
      }),
      RUNS,
    );
  });

  it("property: fewer cores or less memory never raises the particle count", () => {
    fc.assert(
      fc.property(signals, fc.integer({ min: 1, max: 64 }), fc.constantFrom(0.5, 1, 2, 4, 8), (s, cores, mem) => {
        const base = { ...s, reducedMotion: false, webgl: true, hardwareConcurrency: cores, deviceMemory: mem };
        const fewer = selectTier({ ...base, hardwareConcurrency: Math.max(1, Math.floor(cores / 2)) });
        const lessMem = selectTier({ ...base, deviceMemory: mem / 2 });
        const full = selectTier(base);
        expect(fewer.particles).toBeLessThanOrEqual(full.particles);
        expect(lessMem.particles).toBeLessThanOrEqual(full.particles);
      }),
      RUNS,
    );
  });

  it("examples: 16-core desktop, 8 GB tablet, 4-core phone", () => {
    const base = { dpr: 3, reducedMotion: false, webgl: true, height: 900 };
    const desk = selectTier({ ...base, hardwareConcurrency: 16, deviceMemory: 8, width: 1920 });
    expect(desk).toMatchObject({ tier: "high", particles: 6000, dpr: 2, renderer: "webgl", pointer: true });
    const tab = selectTier({ ...base, hardwareConcurrency: 6, deviceMemory: 8, width: 1024 });
    expect(tab).toMatchObject({ tier: "mid", particles: 3000, dpr: 1.5 });
    const phone = selectTier({ ...base, hardwareConcurrency: 4, deviceMemory: 4, width: 390 });
    expect(phone).toMatchObject({ tier: "mobile", particles: 900, dpr: 1.5, pointer: false });
  });
});

describe("planMotion", () => {
  // Feature: necrocommit, Property 55: Reduced motion disables all scrubbed motion
  // Validates: Requirements 87.4, 92.5
  it("property: reduced motion turns everything off, otherwise everything is on", () => {
    fc.assert(
      fc.property(fc.boolean(), (reduced) => {
        const p = planMotion(reduced);
        expect(p.scrub).toBe(!reduced);
        expect(p.drift).toBe(!reduced);
        expect(p.pointerField).toBe(!reduced);
        expect(p.words).toBe(reduced ? "static" : "animated");
      }),
      RUNS,
    );
  });
});

describe("words", () => {
  // Feature: necrocommit, Property 56: Word splitting preserves the text
  // Validates: Requirements 87.1, 87.6
  it("property: split then join equals whitespace-normalised input", () => {
    fc.assert(
      fc.property(fc.string({ unit: "binary" }), (text) => {
        expect(splitWords(text).join(" ")).toBe(text.split(/\s+/u).filter(Boolean).join(" "));
      }),
      RUNS,
    );
  });

  it("property: wordOpacity is in 0..1, rises with progress and falls with index", () => {
    fc.assert(
      fc.property(
        fc.double({ min: 0, max: 1, noNaN: true }),
        fc.double({ min: 0, max: 1, noNaN: true }),
        fc.integer({ min: 1, max: 200 }),
        fc.integer({ min: 0, max: 199 }),
        fc.integer({ min: 0, max: 199 }),
        (p1, p2, total, i1, i2) => {
          const [pa, pb] = p1 <= p2 ? [p1, p2] : [p2, p1];
          const [ia, ib] = i1 <= i2 ? [i1, i2] : [i2, i1];
          expect(wordOpacity(pa, ia, total)).toBeLessThanOrEqual(wordOpacity(pb, ia, total));
          expect(wordOpacity(pa, ib, total)).toBeLessThanOrEqual(wordOpacity(pa, ia, total));
          const o = wordOpacity(pa, ia, total);
          expect(o).toBeGreaterThanOrEqual(0);
          expect(o).toBeLessThanOrEqual(1);
        },
      ),
      RUNS,
    );
  });

  it("handles punctuation and Unicode", () => {
    expect(splitWords("  Why was\tthis\nchanged?  Åsa — “quoted”  ")).toEqual(["Why", "was", "this", "changed?", "Åsa", "—", "“quoted”"]);
    expect(splitWords("")).toEqual([]);
  });
});
