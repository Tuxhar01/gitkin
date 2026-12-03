import { expect, test, type Page } from "@playwright/test";
import { frameScreenRect } from "../../src/engine/viewLayout.ts";
import { kinSchedule, shotBox } from "../../src/lib/showcase.ts";
import { KIN_PIN_VIEWPORTS } from "../../src/scenes/kin.ts";

const NAV = 64;
const STEPS = 4;
const TOL = 4;

async function ready(page: Page, w: number, h: number): Promise<void> {
  await page.setViewportSize({ width: w, height: h });
  await page.goto("/?debug");
  await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 20_000 });
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  await page.waitForTimeout(600);
}

/** Scroll position (px) for a timeline time inside the Chapter 05 pin. */
async function pinY(page: Page, time: number): Promise<number> {
  const { top, vh } = await page.evaluate(() => ({
    top: (document.getElementById("kin") as HTMLElement).getBoundingClientRect().top + window.scrollY,
    vh: window.innerHeight,
  }));
  const total = kinSchedule(STEPS).total;
  return top - NAV + (time / total) * Math.round(vh * KIN_PIN_VIEWPORTS);
}

async function goToRest(page: Page, step: number): Promise<void> {
  const [a, b] = kinSchedule(STEPS).rest[step];
  const y = await pinY(page, (a + b) / 2);
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
  await page.waitForTimeout(2200);
}

interface Box {
  l: number;
  t: number;
  r: number;
  b: number;
}

/** Measures one pinned step: line boxes, their clipping ancestor, the viewport and the effective opacity. */
function measure(page: Page, step: number): Promise<{
  lines: Box[];
  desc: Box;
  clip: Box;
  vp: Box;
  headOp: number;
  descOp: number;
  masked: boolean;
  lineShift: number[];
}> {
  return page.evaluate((i) => {
    const li = document.querySelectorAll(".kin-step")[i] as HTMLElement;
    const box = (e: Element): Box => {
      const r = e.getBoundingClientRect();
      return { l: r.left, t: r.top, r: r.right, b: r.bottom };
    };
    const eff = (e: Element | null): number => {
      let o = 1;
      for (let n = e; n; n = n.parentElement) o *= Number(getComputedStyle(n).opacity);
      return o;
    };
    const clipOf = (e: Element): Element => {
      for (let n = e.parentElement; n; n = n.parentElement) {
        const s = getComputedStyle(n);
        if (s.overflowX !== "visible" || s.overflowY !== "visible") return n;
      }
      return document.documentElement;
    };
    const h = li.querySelector(".kin-h") as HTMLElement;
    const p = li.querySelector(".kin-p") as HTMLElement;
    const spans = Array.from(h.querySelectorAll(".ln > span")) as HTMLElement[];
    return {
      lines: spans.map(box),
      desc: box(p),
      clip: box(clipOf(h)),
      vp: { l: 0, t: 0, r: document.documentElement.clientWidth, b: window.innerHeight },
      headOp: eff(h),
      descOp: eff(p),
      masked: h.classList.contains("is-moving"),
      lineShift: spans.map((s) => new DOMMatrixReadOnly(getComputedStyle(s).transform).m42),
    };
  }, step);
}

const inside = (a: Box, o: Box, slack = 1): boolean => a.l >= o.l - slack && a.t >= o.t - slack && a.r <= o.r + slack && a.b <= o.b + slack;

for (const [w, h] of [
  [1440, 900],
  [1280, 720],
] as const) {
  test(`Meet Kin steps rest fully readable at ${w}x${h}`, async ({ page }) => {
    test.setTimeout(120_000);
    await ready(page, w, h);
    for (let i = 0; i < STEPS; i++) {
      await goToRest(page, i);
      const m = await measure(page, i);
      expect(m.lines.length, `step ${i} lines`).toBeGreaterThanOrEqual(2);
      for (const ln of m.lines) {
        expect(inside(ln, m.clip), `step ${i} line ${JSON.stringify(ln)} in clip ${JSON.stringify(m.clip)}`).toBe(true);
        expect(inside(ln, m.vp), `step ${i} line in viewport`).toBe(true);
      }
      expect(inside(m.desc, m.clip), `step ${i} description in clip`).toBe(true);
      expect(inside(m.desc, m.vp), `step ${i} description in viewport`).toBe(true);
      expect(m.headOp).toBeGreaterThan(0.98);
      expect(m.descOp).toBeGreaterThan(0.98);
      expect(m.masked, `step ${i} mask off at rest`).toBe(false);
      for (const s of m.lineShift) expect(Math.abs(s)).toBeLessThan(0.5);
    }
  });
}

for (const [w, h] of [
  [1440, 900],
  [1920, 1080],
  [1280, 720],
] as const) {
  test(`Meet Kin screenshot lands on the particle frame at ${w}x${h}`, async ({ page }) => {
    test.setTimeout(120_000);
    await ready(page, w, h);
    await goToRest(page, 0);
    const got = await page.evaluate(() => {
      const r = (document.querySelectorAll(".kin-shot")[0] as HTMLElement).getBoundingClientRect();
      return { x: r.left, y: r.top, w: r.width, h: r.height, cw: document.documentElement.clientWidth, ch: window.innerHeight };
    });
    const frame = frameScreenRect(got.cw, got.ch);
    const want = shotBox(frame, 1.6, 14, 7, { minX: got.cw * 0.3, maxX: got.cw - 8 });
    for (const k of ["x", "y", "w", "h"] as const) expect(Math.abs(got[k] - want[k]), `${k}: ${got[k]} vs ${want[k]}`).toBeLessThanOrEqual(TOL);
    // It sits inside the frame and is centred on it.
    expect(got.x).toBeGreaterThanOrEqual(frame.x - TOL);
    expect(got.x + got.w).toBeLessThanOrEqual(frame.x + frame.w + TOL);
    expect(got.y).toBeGreaterThanOrEqual(frame.y - TOL);
    expect(got.y + got.h).toBeLessThanOrEqual(frame.y + frame.h + TOL);
    expect(Math.abs(got.x + got.w / 2 - (frame.x + frame.w / 2))).toBeLessThanOrEqual(TOL);
    expect(Math.abs(got.y + got.h / 2 - (frame.y + frame.h / 2))).toBeLessThanOrEqual(TOL);
    // Large: at least half the viewport width.
    expect(got.w / got.cw).toBeGreaterThan(0.5);
  });
}

test("Meet Kin screenshot is fully opaque with no overlay above it", async ({ page }) => {
  test.setTimeout(120_000);
  await ready(page, 1440, 900);
  for (let i = 0; i < STEPS; i++) {
    await goToRest(page, i);
    const r = await page.evaluate((idx) => {
      const fig = document.querySelectorAll(".kin-shot")[idx] as HTMLElement;
      const img = fig.querySelector("img") as HTMLImageElement;
      const b = img.getBoundingClientRect();
      const effective = (e: Element | null): number => {
        let o = 1;
        for (let n = e; n; n = n.parentElement) o *= Number(getComputedStyle(n).opacity);
        return o;
      };
      const pts: Array<[number, number]> = [
        [0.1, 0.1],
        [0.9, 0.1],
        [0.5, 0.5],
        [0.1, 0.9],
        [0.9, 0.9],
      ];
      const above: Array<{ tag: string; opacity: number; bg: string }> = [];
      for (const [fx, fy] of pts) {
        for (const e of document.elementsFromPoint(b.left + b.width * fx, b.top + b.height * fy)) {
          if (e === img) break;
          const s = getComputedStyle(e);
          const bg = s.backgroundColor;
          const painted = bg !== "rgba(0, 0, 0, 0)" || s.backgroundImage !== "none";
          if (painted && !e.contains(img)) above.push({ tag: e.tagName, opacity: effective(e), bg });
        }
      }
      return { figOp: effective(fig), imgOp: effective(img), fit: getComputedStyle(img).objectFit, ratio: b.width / b.height, above, bw: b.width };
    }, i);
    expect(r.figOp, `step ${i} figure`).toBeGreaterThan(0.98);
    expect(r.imgOp).toBeGreaterThan(0.98);
    expect(r.fit).toBe("contain");
    expect(r.ratio).toBeCloseTo(1.6, 1);
    // The other steps' figures stack above at opacity 0; nothing visible may cover the image.
    expect(r.above.filter((o) => o.opacity > 0.1), "visible painted element above the screenshot").toEqual([]);
  }
});

test("Meet Kin on a 390x844 screen: every step heading is fully visible when scrolled into view", async ({ page }) => {
  test.setTimeout(120_000);
  await ready(page, 390, 844);
  for (let i = 0; i < STEPS; i++) {
    await page.evaluate((idx) => {
      const el = document.querySelectorAll(".kin-step")[idx] as HTMLElement;
      const y = el.getBoundingClientRect().top + window.scrollY;
      window.scrollTo({ top: y - 120, behavior: "instant" });
    }, i);
    await page.waitForTimeout(1500);
    const m = await page.evaluate((idx) => {
      const li = document.querySelectorAll(".kin-step")[idx] as HTMLElement;
      const h = li.querySelector(".kin-h") as HTMLElement;
      const fig = li.querySelector(".kin-shot") as HTMLElement;
      const p = li.querySelector(".kin-p") as HTMLElement;
      const spans = Array.from(h.querySelectorAll(".ln > span")) as HTMLElement[];
      const rect = (e: Element): { t: number; b: number; l: number; r: number } => {
        const r = e.getBoundingClientRect();
        return { t: r.top, b: r.bottom, l: r.left, r: r.right };
      };
      return {
        lines: spans.map(rect),
        shift: spans.map((s) => new DOMMatrixReadOnly(getComputedStyle(s).transform).m42),
        masked: h.classList.contains("is-moving"),
        fig: rect(fig),
        head: rect(h),
        desc: rect(p),
        descOp: Number(getComputedStyle(p).opacity),
        vw: document.documentElement.clientWidth,
        vh: window.innerHeight,
      };
    }, i);
    for (const ln of m.lines) {
      expect(ln.l).toBeGreaterThanOrEqual(-1);
      expect(ln.r).toBeLessThanOrEqual(m.vw + 1);
      expect(ln.t).toBeGreaterThanOrEqual(0);
      expect(ln.b).toBeLessThanOrEqual(m.vh);
    }
    for (const s of m.shift) expect(Math.abs(s)).toBeLessThan(0.5);
    expect(m.masked).toBe(false);
    expect(m.descOp).toBeGreaterThan(0.98);
    // Screenshot first, caption after it.
    expect(m.fig.b).toBeLessThanOrEqual(m.head.t + 1);
    expect(m.desc.t).toBeGreaterThanOrEqual(m.head.b - 1);
  }
});

if (process.env.KIN_CAPTURE) {
  for (const [w, h] of [
    [1440, 900],
    [1920, 1080],
    [390, 844],
  ] as const) {
    test(`capture Meet Kin ${w}x${h}`, async ({ page }) => {
      test.setTimeout(180_000);
      await ready(page, w, h);
      const dir = "scratch/p16/kin";
      if (w === 390) {
        for (let i = 0; i < STEPS; i++) {
          await page.evaluate((idx) => {
            const el = document.querySelectorAll(".kin-step")[idx] as HTMLElement;
            window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 100, behavior: "instant" });
          }, i);
          await page.waitForTimeout(1500);
          await page.screenshot({ path: `${dir}/${w}-step${i + 1}.png` });
        }
        return;
      }
      const s = kinSchedule(STEPS);
      for (let i = 0; i < STEPS; i++) {
        await goToRest(page, i);
        await page.screenshot({ path: `${dir}/${w}-step${i + 1}-rest.png` });
        if (i < STEPS - 1) {
          const y = await pinY(page, s.changeAt[i + 1] + 0.6);
          await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
          await page.waitForTimeout(2200);
          await page.screenshot({ path: `${dir}/${w}-step${i + 1}-to-${i + 2}-transition.png` });
        }
      }
    });
  }
}
