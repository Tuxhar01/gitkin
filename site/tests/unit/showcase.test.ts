import { beforeEach, describe, expect, it, vi } from "vitest";
import fc from "fast-check";
import { countAt, finalText, formatCount, initCountUp } from "../../src/lib/countup.ts";
import { KIN_TIMING, kinActiveStep, kinSchedule, landingPose, shotBox, stepIndex } from "../../src/lib/showcase.ts";
import { VOICE_STATES, voiceStateAt } from "../../src/lib/voiceStates.ts";
import { initFeatures, nextFeatureIndex } from "../../src/lib/features.ts";

describe("countup", () => {
  it("ends exactly at the final value, never above, and is monotonic", () => {
    fc.assert(
      fc.property(fc.integer({ min: 0, max: 100000 }), (target) => {
        expect(countAt(target, 1)).toBe(target);
        expect(countAt(target, 5)).toBe(target);
        let prev = 0;
        for (let i = 0; i <= 20; i++) {
          const v = countAt(target, i / 20);
          expect(v).toBeLessThanOrEqual(target);
          expect(v).toBeGreaterThanOrEqual(prev);
          prev = v;
        }
      }),
      { numRuns: 100 },
    );
  });
  it("formats with suffix and the DOM keeps final text under reduced motion", () => {
    expect(formatCount(22, "/22")).toBe("22/22");
    document.body.innerHTML = '<span data-count="16" data-suffix="/18">16/18</span>';
    const el = document.querySelector<HTMLElement>("[data-count]")!;
    expect(finalText(el)).toBe("16/18");
    initCountUp(document, { reduced: true })();
    expect(el.textContent).toBe("16/18");
  });
  it("animates on intersect, settles exactly on the final text and disconnects", () => {
    document.body.innerHTML = '<span data-count="565">565</span>';
    const el = document.querySelector<HTMLElement>("[data-count]")!;
    let cb: (e: Array<{ isIntersecting: boolean; target: Element }>) => void = () => {};
    const disconnect = vi.fn();
    class IO {
      constructor(c: typeof cb) {
        cb = c;
      }
      observe(): void {}
      unobserve(): void {}
      disconnect = disconnect;
    }
    let now = 0;
    const queue: Array<(t: number) => void> = [];
    const win = {
      IntersectionObserver: IO,
      performance: { now: () => now },
      requestAnimationFrame: (f: (t: number) => void) => queue.push(f),
      cancelAnimationFrame: () => {},
    } as unknown as Window & typeof globalThis;
    const stop = initCountUp(document, { reduced: false, durationMs: 1000, win });
    cb([{ isIntersecting: true, target: el }]);
    expect(el.textContent).toBe("0");
    now = 500;
    queue.shift()!(now);
    expect(Number(el.textContent)).toBeGreaterThan(0);
    expect(Number(el.textContent)).toBeLessThan(565);
    now = 1200;
    queue.shift()!(now);
    expect(el.textContent).toBe("565");
    stop();
    expect(disconnect).toHaveBeenCalled();
    expect(el.textContent).toBe("565");
  });
});

describe("showcase", () => {
  it("stepIndex is bounded and monotonic", () => {
    fc.assert(
      fc.property(fc.double({ min: -2, max: 3, noNaN: true }), fc.double({ min: -2, max: 3, noNaN: true }), fc.integer({ min: 1, max: 8 }), (a, b, n) => {
        const [lo, hi] = a <= b ? [a, b] : [b, a];
        const i = stepIndex(lo, n);
        const j = stepIndex(hi, n);
        expect(i).toBeGreaterThanOrEqual(0);
        expect(j).toBeLessThanOrEqual(n - 1);
        expect(i).toBeLessThanOrEqual(j);
      }),
      { numRuns: 100 },
    );
    expect(stepIndex(Number.NaN, 4)).toBe(0);
    expect(stepIndex(1, 4)).toBe(3);
  });
  it("landingPose is bounded and monotonic", () => {
    let prev = landingPose(0);
    expect(prev.rotateX).toBeCloseTo(15);
    for (let i = 1; i <= 20; i++) {
      const p = landingPose(i / 20);
      expect(p.rotateX).toBeLessThanOrEqual(prev.rotateX);
      expect(p.scale).toBeGreaterThanOrEqual(prev.scale);
      expect(p.opacity).toBeGreaterThanOrEqual(prev.opacity);
      expect(p.opacity).toBeLessThanOrEqual(1);
      prev = p;
    }
    const end = landingPose(1);
    expect(end.rotateX).toBeCloseTo(0);
    expect(end.scale).toBeCloseTo(1);
    expect(landingPose(9).scale).toBeCloseTo(1);
    expect(landingPose(-3).opacity).toBe(0);
  });
});

describe("Meet Kin schedule", () => {
  it("each step holds 35-45% of its slot and rest windows never overlap a change", () => {
    const s = kinSchedule(4);
    const slot = KIN_TIMING.enter + KIN_TIMING.hold;
    expect(KIN_TIMING.hold / slot).toBeGreaterThanOrEqual(0.35);
    expect(KIN_TIMING.hold / slot).toBeLessThanOrEqual(0.45);
    for (let i = 0; i < 4; i++) {
      expect(s.rest[i][1]).toBeGreaterThan(s.rest[i][0]);
      if (i > 0) {
        expect(s.rest[i][0]).toBeGreaterThanOrEqual(s.changeAt[i] + KIN_TIMING.enter);
        expect(s.changeAt[i]).toBeGreaterThanOrEqual(s.rest[i - 1][1]);
      }
    }
    expect(s.total).toBeGreaterThanOrEqual(s.rest[3][1]);
  });
  it("kinActiveStep is the step whose rest window holds the time, and is monotonic", () => {
    const s = kinSchedule(4);
    s.rest.forEach(([a, b], i) => {
      for (const t of [a, (a + b) / 2, b]) expect(kinActiveStep(t, 4)).toBe(i);
    });
    expect(kinActiveStep(Number.NaN, 4)).toBe(0);
    let prev = 0;
    for (let t = -1; t < s.total + 1; t += 0.05) {
      const k = kinActiveStep(t, 4);
      expect(k).toBeGreaterThanOrEqual(prev);
      prev = k;
    }
  });
  it("shotBox keeps the image aspect, stays inside the frame and is centred", () => {
    fc.assert(
      fc.property(fc.integer({ min: 300, max: 1800 }), fc.integer({ min: 200, max: 1000 }), (w, h) => {
        const frame = { x: 100, y: 50, w, h };
        const b = shotBox(frame, 1.6, 14, 7);
        expect((b.w - 14) / (b.h - 14)).toBeCloseTo(1.6, 6);
        expect(b.x).toBeGreaterThanOrEqual(frame.x + 14 - 1e-6);
        expect(b.x + b.w).toBeLessThanOrEqual(frame.x + w - 14 + 1e-6);
        expect(b.y).toBeGreaterThanOrEqual(frame.y + 14 - 1e-6);
        expect(b.y + b.h).toBeLessThanOrEqual(frame.y + h - 14 + 1e-6);
        expect(b.x + b.w / 2).toBeCloseTo(frame.x + w / 2, 6);
        expect(b.y + b.h / 2).toBeCloseTo(frame.y + h / 2, 6);
      }),
      { numRuns: 100 },
    );
    const bounded = shotBox({ x: 0, y: 0, w: 1000, h: 800 }, 1.6, 0, 0, { minX: 300 });
    expect(bounded.x).toBeGreaterThanOrEqual(300);
  });
});
describe("voiceStates", () => {
  it("cycles ready, listening, investigating, speaking over progress", () => {
    expect(VOICE_STATES).toEqual(["ready", "listening", "investigating", "speaking"]);
    expect([0.05, 0.3, 0.55, 0.9].map(voiceStateAt)).toEqual(["ready", "listening", "investigating", "speaking"]);
    expect(voiceStateAt(1)).toBe("speaking");
    expect(voiceStateAt(-1)).toBe("ready");
    expect(voiceStateAt(Number.NaN)).toBe("ready");
  });
});

describe("features", () => {
  const html = `<ol data-features>${[0, 1, 2]
    .map(
      (i) =>
        `<li><h3><button type="button" id="b${i}" aria-expanded="true" aria-controls="p${i}">F${i}</button></h3><div id="p${i}">panel ${i}</div></li>`,
    )
    .join("")}</ol>`;
  const mq = (matches: boolean): MediaQueryList => ({ matches, addEventListener: () => {} }) as unknown as MediaQueryList;
  const btn = (i: number): HTMLButtonElement => document.getElementById(`b${i}`) as HTMLButtonElement;
  const expanded = (): string[] => [0, 1, 2].map((i) => btn(i).getAttribute("aria-expanded") ?? "");
  beforeEach(() => {
    document.body.innerHTML = html;
  });

  it("keyboard index mapping wraps and ignores other keys", () => {
    expect(nextFeatureIndex(0, "ArrowUp", 3)).toBe(2);
    expect(nextFeatureIndex(2, "ArrowDown", 3)).toBe(0);
    expect(nextFeatureIndex(1, "Home", 3)).toBe(0);
    expect(nextFeatureIndex(1, "End", 3)).toBe(2);
    expect(nextFeatureIndex(1, "a", 3)).toBeNull();
  });
  it("wide: exactly one item open; click and arrow keys move it", () => {
    initFeatures(document, mq(true));
    expect(expanded()).toEqual(["true", "false", "false"]);
    expect(document.getElementById("p1")!.hidden).toBe(true);
    btn(2).click();
    expect(expanded()).toEqual(["false", "false", "true"]);
    btn(2).dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true, cancelable: true }));
    expect(expanded()).toEqual(["false", "true", "false"]);
    expect(document.activeElement).toBe(btn(1));
    expect(document.getElementById("p1")!.hidden).toBe(false);
  });
  it("narrow: items toggle independently", () => {
    initFeatures(document, mq(false));
    btn(1).click();
    expect(expanded()).toEqual(["true", "true", "false"]);
    btn(0).click();
    expect(expanded()).toEqual(["false", "true", "false"]);
  });
});
