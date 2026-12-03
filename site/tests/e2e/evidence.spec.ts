import { expect, test, type Page } from "@playwright/test";
import { evidenceScreenPoints } from "../../src/engine/viewLayout.ts";

// Phase 16, task 96: the Chapter 04 connector stays out of the claim text and lands on the node.

const NAV = 64;
const SAMPLES = 40;
const PAD = 4;
const TARGET = 1 * 8 + 2;
const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
  { width: 1280, height: 720 },
] as const;

async function ready(page: Page): Promise<void> {
  await page.goto("/?debug");
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  await page.waitForTimeout(600);
}

/** Scroll so the Chapter 04 timeline sits at `time` (0..10), after the connector has fully drawn. */
async function scrollToTime(page: Page, time: number): Promise<void> {
  const y = await page.evaluate(
    ({ time: t, nav }) => {
      const top = (document.getElementById("evidence") as HTMLElement).getBoundingClientRect().top + window.scrollY;
      return top - nav + (t / 10) * Math.round(window.innerHeight * 2);
    },
    { time, nav: NAV },
  );
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
  // The timeline scrubs with a 0.6 s lag.
  await page.waitForTimeout(2200);
}

interface Rect {
  l: number;
  t: number;
  r: number;
  b: number;
}

/** Path points in screen px, the text line rects, and the path end. */
function sample(page: Page): Promise<{ pts: Array<[number, number]>; rects: Rect[]; end: [number, number]; offset: number; opacity: number }> {
  return page.evaluate((n) => {
    const path = document.querySelector<SVGPathElement>(".eo-link") as SVGPathElement;
    const svg = document.getElementById("evidence-overlay") as unknown as SVGSVGElement;
    const m = path.getScreenCTM() as DOMMatrix;
    const len = path.getTotalLength();
    const toScreen = (p: DOMPoint): [number, number] => {
      const q = p.matrixTransform(m);
      return [q.x, q.y];
    };
    const pts = Array.from({ length: n + 1 }, (_, i) => toScreen(path.getPointAtLength((len * i) / n)));
    const rects: Rect[] = [];
    for (const sel of [".ac-claim", ".ac-q", ".ac-label"]) {
      const range = document.createRange();
      range.selectNodeContents(document.querySelector(sel) as Element);
      for (const r of Array.from(range.getClientRects())) {
        if (r.width > 0 && r.height > 0) rects.push({ l: r.left, t: r.top, r: r.right, b: r.bottom });
      }
    }
    return {
      pts,
      rects,
      end: toScreen(path.getPointAtLength(len)),
      offset: Number(getComputedStyle(path).strokeDashoffset.replace("px", "")),
      opacity: Number(getComputedStyle(svg).opacity),
    };
  }, SAMPLES);
}

for (const vp of VIEWPORTS) {
  test.describe(`evidence connector, ${vp.width}x${vp.height}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    test("path avoids claim text lines and ends on the node centre", async ({ page }) => {
      await ready(page);
      await scrollToTime(page, 7.5);
      const s = await sample(page);
      expect(s.opacity, "overlay visible").toBeGreaterThan(0.95);
      expect(s.offset, "connector fully drawn").toBeCloseTo(0, 0);
      expect(s.rects.length, "text line rects found").toBeGreaterThan(3);
      for (const [x, y] of s.pts) {
        for (const r of s.rects) {
          const inside = x >= r.l - PAD && x <= r.r + PAD && y >= r.t - PAD && y <= r.b + PAD;
          expect(inside, `point (${x.toFixed(1)}, ${y.toFixed(1)}) inside text rect ${JSON.stringify(r)}`).toBe(false);
        }
      }
      const w = await page.evaluate(() => document.documentElement.clientWidth);
      const node = evidenceScreenPoints(w, vp.height)[TARGET];
      expect(Math.hypot(s.end[0] - node.x, s.end[1] - node.y)).toBeLessThanOrEqual(4);
    });

    test("stays aligned after a resize", async ({ page }) => {
      await ready(page);
      await page.setViewportSize({ width: vp.width - 120, height: vp.height - 60 });
      await page.waitForTimeout(800);
      await scrollToTime(page, 7.5);
      const s = await sample(page);
      const w = await page.evaluate(() => document.documentElement.clientWidth);
      const node = evidenceScreenPoints(w, vp.height - 60)[TARGET];
      expect(Math.hypot(s.end[0] - node.x, s.end[1] - node.y)).toBeLessThanOrEqual(4);
      for (const [x, y] of s.pts) {
        for (const r of s.rects) {
          expect(x >= r.l - PAD && x <= r.r + PAD && y >= r.t - PAD && y <= r.b + PAD).toBe(false);
        }
      }
    });
  });
}

test.describe("evidence card, mobile 390x844", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("card height is its content plus about 32px, and the copy has no present-tense 'now'", async ({ page }) => {
    await ready(page);
    const m = await page.evaluate(() => {
      const card = document.querySelector(".answer-card") as HTMLElement;
      const kids = Array.from(card.children) as HTMLElement[];
      const first = kids[0].getBoundingClientRect();
      const last = kids[kids.length - 1].getBoundingClientRect();
      return {
        card: card.getBoundingClientRect().height,
        content: last.bottom - first.top,
        claim: (card.querySelector(".ac-claim") as HTMLElement).textContent ?? "",
        label: (card.querySelector(".ac-label") as HTMLElement).textContent ?? "",
      };
    });
    expect(m.card).toBeLessThanOrEqual(m.content + 34);
    expect(m.claim).not.toMatch(/\bnow\b/i);
    expect(m.claim).toContain("burst retries overloaded the queue");
    expect(m.label).toMatch(/illustrative/i);
  });
});
