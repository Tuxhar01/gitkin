import fc from "fast-check";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { bindStage, FADE_BAND, READABLE_AT, stageVisibility, type StageBoxes } from "../../src/scenes/stage.ts";

const boxes = fc
  .record({
    viewport: fc.integer({ min: 320, max: 2400 }),
    narrativeEnd: fc.integer({ min: 1000, max: 30000 }),
    gap: fc.integer({ min: 0, max: 3000 }),
    scrollY: fc.integer({ min: -200, max: 60000 }),
  })
  .map((r): StageBoxes => ({ scrollY: r.scrollY, viewport: r.viewport, narrativeEnd: r.narrativeEnd, postStart: r.narrativeEnd + r.gap }));

// Feature: necrocommit, Property 58: Stage visibility is bounded and deterministic
// **Validates: Requirements 94.1, 94.9**
describe("Property 58: stageVisibility is bounded and deterministic", () => {
  it("returns opacity in [0, 1], active only when opacity > 0, and the same result twice", () => {
    fc.assert(
      fc.property(boxes, (b) => {
        const a = stageVisibility(b);
        expect(a.opacity).toBeGreaterThanOrEqual(0);
        expect(a.opacity).toBeLessThanOrEqual(1);
        expect(a.active).toBe(a.opacity > 0);
        expect(stageVisibility({ ...b })).toEqual(a);
      }),
      { numRuns: 300 },
    );
  });
});

// Feature: necrocommit, Property 59: Post-narrative scroll hides the Stage
// **Validates: Requirements 94.3, 94.4**
describe("Property 59: post-narrative scroll hides the Stage", () => {
  it("is hidden and inactive at or past the point where How It Works is readable", () => {
    fc.assert(
      fc.property(boxes, fc.integer({ min: 0, max: 20000 }), (b, extra) => {
        const readableAt = b.postStart - b.viewport * READABLE_AT;
        const v = stageVisibility({ ...b, scrollY: readableAt + extra });
        expect(v).toEqual({ opacity: 0, active: false });
      }),
      { numRuns: 300 },
    );
  });

  it("is monotone non-increasing in scrollY, fully visible in the narrative", () => {
    fc.assert(
      fc.property(boxes, fc.integer({ min: 0, max: 5000 }), (b, d) => {
        const lo = stageVisibility({ ...b, scrollY: b.scrollY });
        const hi = stageVisibility({ ...b, scrollY: b.scrollY + d });
        expect(hi.opacity).toBeLessThanOrEqual(lo.opacity);
      }),
      { numRuns: 300 },
    );
    const b = { scrollY: 0, viewport: 900, narrativeEnd: 9000, postStart: 9000 };
    expect(stageVisibility(b)).toEqual({ opacity: 1, active: true });
    expect(stageVisibility({ ...b, scrollY: b.narrativeEnd - b.viewport - 1 })).toEqual({ opacity: 1, active: true });
  });

  it("fades within a short band that ends before How It Works is readable", () => {
    const b = { scrollY: 0, viewport: 1000, narrativeEnd: 8000, postStart: 8000 };
    const readableAt = b.postStart - 1000 * READABLE_AT;
    const mid = stageVisibility({ ...b, scrollY: readableAt - (1000 * FADE_BAND) / 2 });
    expect(mid.opacity).toBeGreaterThan(0.4);
    expect(mid.opacity).toBeLessThan(0.6);
    expect(stageVisibility({ ...b, scrollY: readableAt }).active).toBe(false);
  });
});

describe("bindStage", () => {
  let stage: HTMLElement;
  const rect = (top: number, bottom: number) => () => ({ top, bottom, left: 0, right: 0, width: 0, height: bottom - top, x: 0, y: top, toJSON: () => ({}) }) as DOMRect;

  beforeEach(() => {
    document.body.innerHTML = `<div id="stage"></div><section id="kin"></section><section id="how"></section>`;
    stage = document.getElementById("stage") as HTMLElement;
    // Both sections sit at fixed document positions: kin ends at 5000, how starts at 5000.
    const y = () => window.scrollY;
    (document.getElementById("kin") as HTMLElement).getBoundingClientRect = () => rect(4000 - y(), 5000 - y())();
    (document.getElementById("how") as HTMLElement).getBoundingClientRect = () => rect(5000 - y(), 6000 - y())();
  });
  afterEach(() => {
    Object.defineProperty(window, "scrollY", { value: 0, configurable: true });
  });

  const at = (y: number): void => {
    Object.defineProperty(window, "scrollY", { value: y, configurable: true });
  };

  it("syncs at registration, hides past the narrative, restores on return and tells the field", () => {
    const calls: boolean[] = [];
    at(9000);
    const binding = bindStage({ doc: document, win: window, stage });
    binding.setField({ setActive: (a) => void calls.push(a) });
    expect(stage.style.visibility).toBe("hidden");
    expect(stage.dataset.active).toBe("false");
    expect(calls).toEqual([false]);

    at(100);
    binding.sync();
    expect(stage.style.visibility).toBe("");
    expect(stage.style.opacity).toBe("");
    expect(stage.dataset.active).toBe("true");
    expect(calls).toEqual([false, true]);
    binding.destroy();
  });

  it("recomputes on hashchange, pageshow and resize, and stops after destroy", () => {
    const binding = bindStage({ doc: document, win: window, stage });
    expect(stage.dataset.active).toBe("true");
    for (const ev of ["hashchange", "pageshow", "resize"]) {
      at(0);
      binding.sync();
      at(9000);
      window.dispatchEvent(new Event(ev));
      expect(stage.dataset.active, ev).toBe("false");
    }
    binding.destroy();
    at(0);
    window.dispatchEvent(new Event("hashchange"));
    expect(stage.dataset.active).toBe("false");
  });
});
