import fc from "fast-check";
import { describe, expect, it, vi } from "vitest";
import { FORMATION_ORDER } from "../../src/engine/formations.ts";
import { sampleFormations } from "../../src/engine/morph.ts";
import { formationScreenBox, groupLayout } from "../../src/engine/viewLayout.ts";
import { splitWordsInPlace } from "../../src/lib/split.ts";
import { planScenes } from "../../src/scenes/plan.ts";
import { buildStops, chapterProgress, mapScroll } from "../../src/scenes/progress.ts";
import { registerScenes } from "../../src/scenes/index.ts";

const input = {
  viewport: 900,
  chapters: [
    { top: 900, bottom: 2500, pinStart: 836, pinEnd: 1556 },
    { top: 2500, bottom: 4700, pinStart: 2436, pinEnd: 3426 },
    { top: 4700, bottom: 6100 },
    { top: 6100, bottom: 8900, pinStart: 6036, pinEnd: 7836 },
    { top: 8900, bottom: 10200 },
  ],
  dim: [0.3, 0.7, 0.3, 0.2, 0.15],
  heroDim: 0,
  orbitPeak: 1.1,
};

describe("progress mapping", () => {
  const stops = buildStops(input);

  it("holds each chapter's formation while it is on screen", () => {
    input.chapters.forEach((c, i) => {
      const mid = mapScroll((c.top + Math.max(c.top, c.bottom - 720)) / 2 + 1, stops);
      expect(mid.p).toBeCloseTo(chapterProgress(i), 5);
      expect(sampleFormations(mid.p).a === FORMATION_ORDER[i] || sampleFormations(mid.p).b === FORMATION_ORDER[i]).toBe(true);
    });
    expect(chapterProgress(0)).toBe(0);
    expect(chapterProgress(4)).toBe(1);
  });

  // Feature: necrocommit, Property 53: Scroll progress is clamped and monotonic
  it("property: progress stays in 0..1 and never decreases with scroll", () => {
    fc.assert(
      fc.property(fc.array(fc.double({ min: -500, max: 12000, noNaN: true }), { minLength: 2, maxLength: 40 }), (ys) => {
        const sorted = [...ys].sort((a, b) => a - b);
        let prev = -1;
        for (const y of sorted) {
          const m = mapScroll(y, stops);
          expect(m.p).toBeGreaterThanOrEqual(0);
          expect(m.p).toBeLessThanOrEqual(1);
          expect(m.p).toBeGreaterThanOrEqual(prev - 1e-12);
          prev = m.p;
        }
      }),
      { numRuns: 100 },
    );
  });
});

describe("planScenes", () => {
  it("registers nothing under reduced motion", () => {
    expect(planScenes({ reduced: true, wide: true })).toEqual({ register: false, pin: false, overlay: false });
    expect(planScenes({ reduced: false, wide: false })).toEqual({ register: true, pin: false, overlay: false });
    expect(planScenes({ reduced: false, wide: true }).pin).toBe(true);
  });

  it("registerScenes creates no triggers or tweens when the reduced-motion query matches", () => {
    const create = vi.fn();
    const tween = vi.fn();
    const ST = { create, config: vi.fn(), refresh: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn() };
    const gsap = {
      registerPlugin: vi.fn(),
      to: tween,
      from: tween,
      fromTo: tween,
      set: tween,
      timeline: tween,
      matchMedia: () => ({
        // Evaluate like a browser with reduced motion on.
        add: (conds: Record<string, string>, fn: (c: { conditions: Record<string, boolean> }) => unknown) => {
          const conditions = Object.fromEntries(Object.keys(conds).map((k) => [k, k === "reduce"]));
          fn({ conditions });
        },
        revert: vi.fn(),
      }),
    };
    const destroy = registerScenes({ gsap: gsap as never, ScrollTrigger: ST as never, doc: document, win: window, field: null, fixedProgress: false });
    expect(create).not.toHaveBeenCalled();
    expect(tween).not.toHaveBeenCalled();
    expect(document.documentElement.classList.contains("scenes-on")).toBe(false);
    destroy();
  });
});

describe("splitWordsInPlace", () => {
  // Feature: necrocommit, Property 56: Word splitting preserves the text
  it("property: textContent is unchanged and words come out in order", () => {
    fc.assert(
      fc.property(fc.array(fc.stringMatching(/^[A-Za-z0-9.,?!']{1,10}$/), { minLength: 1, maxLength: 12 }), (words) => {
        const p = document.createElement("p");
        const text = words.join(" ");
        p.innerHTML = words.length > 1 ? `${words[0]} <em class="kw">${words.slice(1).join(" ")}</em>` : words[0];
        const before = p.textContent;
        const out = splitWordsInPlace(p);
        expect(p.textContent).toBe(before);
        expect(p.textContent).toBe(text.length ? text : "");
        expect(out.map((w) => w.textContent).join(" ")).toBe(text);
      }),
      { numRuns: 100 },
    );
  });
});

describe("formationScreenBox", () => {
  it("places the formation to the right on wide screens and centres it on narrow ones", () => {
    const wide = formationScreenBox(1440, 900);
    expect(wide.x).toBeGreaterThan(1440 * 0.35);
    expect(wide.x + wide.w).toBeLessThan(1440);
    const narrow = formationScreenBox(390, 844);
    expect(narrow.x + narrow.w / 2).toBeCloseTo(195, 0);
  });
});

// Phase 18, Property 60: the wide branch (aspect >= 1.15) returns exactly the pre-Phase-18 values.
// Property 61: the narrow branch keeps the desktop proportion and its box fits inside the viewport.
describe("groupLayout (Phase 18)", () => {
  const HALF_H = 3.2 * Math.tan((40 * Math.PI) / 360);
  const wideReference = (aspect: number) => {
    const halfW = HALF_H * aspect;
    const k = Math.min(1, Math.max(0, (aspect - 1.6) / 0.18));
    return { sx: halfW * (0.58 - 0.05 * k), sy: HALF_H, sz: halfW * 0.5, ox: halfW * (0.37 + 0.035 * k) };
  };

  it("Property 60: wide-branch layout is unchanged", () => {
    fc.assert(
      fc.property(fc.double({ min: 1.15, max: 4, noNaN: true }), (aspect) => {
        expect(groupLayout(aspect)).toEqual(wideReference(aspect));
      }),
      { numRuns: 200 },
    );
  });

  it("Property 61: narrow-branch formation fits and keeps proportion", () => {
    fc.assert(
      fc.property(fc.integer({ min: 280, max: 1100 }), fc.integer({ min: 480, max: 1400 }), (w, h) => {
        fc.pre(w / h < 1.15);
        const g = groupLayout(w / h);
        expect(g.sy / g.sx).toBeGreaterThanOrEqual(1.0);
        expect(g.sy / g.sx).toBeLessThanOrEqual(1.5);
        const box = formationScreenBox(w, h);
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.y).toBeGreaterThanOrEqual(0);
        expect(box.x + box.w).toBeLessThanOrEqual(w + 1e-6);
        expect(box.y + box.h).toBeLessThanOrEqual(h + 1e-6);
        expect(box.x + box.w / 2).toBeCloseTo(w / 2, 6);
      }),
      { numRuns: 200 },
    );
  });
});
