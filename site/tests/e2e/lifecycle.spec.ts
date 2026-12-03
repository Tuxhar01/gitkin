import { expect, test, type Page } from "@playwright/test";

// Phase 16, task 94: the particle Stage is visible only in the narrative, and its render loop
// is paused everywhere after it, however the visitor got there.

const VIEWPORTS = [
  { name: "desktop 1440x900", width: 1440, height: 900 },
  { name: "mobile 390x844", width: 390, height: 844 },
] as const;

type FieldDebug = { mode: string; rendering: boolean };

async function ready(page: Page, url: string, reduced = false): Promise<void> {
  await page.goto(url);
  await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 20_000 });
  if (!reduced) await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  // Let the one-off intro fade of the Stage finish, so opacity 1 means 1.
  await page.waitForFunction(() => (document.getElementById("stage") as HTMLElement).getAnimations().every((a) => a.playState === "finished"), null, {
    timeout: 8000,
  });
  await page.waitForTimeout(500);
}

interface StageState {
  opacity: number;
  visibility: string;
  active: string | undefined;
  rendering: boolean;
  mode: string;
  progress: number;
}

const stageState = (page: Page): Promise<StageState> =>
  page.evaluate(() => {
    const s = document.getElementById("stage") as HTMLElement;
    const cs = getComputedStyle(s);
    const f = (window as unknown as { __gitkinField: FieldDebug }).__gitkinField;
    return {
      opacity: Number(cs.opacity),
      visibility: cs.visibility,
      active: s.dataset.active,
      rendering: f.rendering,
      mode: f.mode,
      progress: Number(s.dataset.progress ?? "NaN"),
    };
  });

const isHidden = (s: StageState): boolean => s.opacity === 0 || s.visibility === "hidden";

async function expectHiddenAndPaused(page: Page, label: string): Promise<void> {
  // Poll: the scroll handler is rAF-throttled and the anchor jump may still be settling.
  await expect.poll(async () => isHidden(await stageState(page)), { message: `${label}: stage hidden`, timeout: 4000 }).toBe(true);
  await expect.poll(async () => (await stageState(page)).active, { message: `${label}: data-active`, timeout: 4000 }).toBe("false");
  await expect.poll(async () => (await stageState(page)).rendering, { message: `${label}: render loop`, timeout: 4000 }).toBe(false);
  // The loop stays quiet: the flag is still false half a second later.
  await page.waitForTimeout(500);
  expect((await stageState(page)).rendering, `${label}: still paused`).toBe(false);
}

/**
 * A fragment reload lands on the target (Requirement 96): the heading sits under the header and
 * within 40% of the viewport, and so the Stage is hidden and paused (Requirement 94).
 */
async function expectLandedOnFeatures(page: Page, label: string): Promise<void> {
  // Wait for the landing correction to stop moving the page.
  let last = -1;
  for (let i = 0; i < 20; i++) {
    await page.waitForTimeout(150);
    const y = await page.evaluate(() => Math.round(window.scrollY));
    if (y === last) break;
    last = y;
  }
  const b = await page.evaluate(() => ({
    top: (document.getElementById("features-title") as HTMLElement).getBoundingClientRect().top,
    headerBottom: (document.querySelector(".site-header") as HTMLElement).getBoundingClientRect().bottom,
    vh: innerHeight,
  }));
  expect(b.top, `${label}: heading under header`).toBeGreaterThanOrEqual(b.headerBottom - 0.5);
  expect(b.top, `${label}: heading within 40% of the viewport`).toBeLessThanOrEqual(b.vh * 0.4);
  await expectHiddenAndPaused(page, label);
}
const scrollToY = (page: Page, y: number): Promise<void> => page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
const docBottom = (page: Page): Promise<number> => page.evaluate(() => document.documentElement.scrollHeight);
const boxOf = (page: Page, id: string): Promise<{ top: number; bottom: number }> =>
  page.evaluate((i) => {
    const r = (document.getElementById(i) as HTMLElement).getBoundingClientRect();
    return { top: r.top + window.scrollY, bottom: r.bottom + window.scrollY };
  }, id);

for (const vp of VIEWPORTS) {
  test.describe(`stage lifecycle, ${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    test("(a) slow wheel scroll to the footer hides the stage and pauses the loop", async ({ page }) => {
      await ready(page, "/?debug");
      await page.mouse.move(vp.width / 2, vp.height / 2);
      for (let i = 0; i < 160; i++) {
        await page.mouse.wheel(0, 500);
        await page.waitForTimeout(25);
        const atEnd = await page.evaluate(() => window.scrollY + innerHeight >= document.documentElement.scrollHeight - 2);
        if (atEnd) break;
      }
      await expectHiddenAndPaused(page, "wheel to footer");
    });

    test("(b) one scrollTo beyond the end", async ({ page }) => {
      await ready(page, "/?debug");
      await scrollToY(page, await docBottom(page));
      await expectHiddenAndPaused(page, "scrollTo bottom");
    });

    test("(c) anchor clicks to #how, #features, #proof (Engineering) and #kiro", async ({ page }) => {
      await ready(page, "/?debug");
      for (const id of ["how", "features", "proof", "kiro"]) {
        // Programmatic click so the collapsed mobile menu does not matter.
        // Not every id has a link any more (How It Works and Engineering are reached by scrolling), so inject one.
      await page.evaluate((i) => {
        const a = document.createElement("a");
        a.href = `#${i}`;
        document.body.append(a);
        a.click();
        a.remove();
      }, id);
        await page.waitForTimeout(1200);
        await expectHiddenAndPaused(page, `anchor #${id}`);
      }
    });

    test("(d) reload at a fragment", async ({ page }) => {
      await ready(page, "/?debug#features");
      await expectLandedOnFeatures(page, "goto /#features");
      // And once the visitor follows the fragment to the section, the Stage is gone.
      await page.evaluate(() => document.getElementById("features")?.scrollIntoView({ behavior: "instant" }));
      await expectHiddenAndPaused(page, "goto /#features then scroll to it");
    });

    test("(e) reverse scroll from the footer into Chapter 05 then Chapter 04", async ({ page }) => {
      await ready(page, "/?debug");
      const kin = await boxOf(page, "kin");
      const evidence = await boxOf(page, "evidence");
      const yKin = Math.round(kin.bottom - vp.height - 150);
      const yEvidence = Math.round(evidence.top + vp.height * 0.4);

      // Forward pass records what the mapping gives at these two positions.
      const forward: number[] = [];
      for (const y of [yEvidence, yKin]) {
        await scrollToY(page, y);
        await page.waitForTimeout(700);
        const s = await stageState(page);
        expect(s.opacity).toBe(1);
        forward.push(s.progress);
      }
      expect(forward[1]).toBeGreaterThan(forward[0]);

      await scrollToY(page, await docBottom(page));
      await expectHiddenAndPaused(page, "footer");

      await scrollToY(page, yKin);
      await expect.poll(async () => (await stageState(page)).opacity, { message: "Ch05 opacity", timeout: 4000 }).toBe(1);
      await expect.poll(async () => (await stageState(page)).rendering, { message: "Ch05 loop", timeout: 4000 }).toBe(true);
      expect((await stageState(page)).active).toBe("true");
      expect((await stageState(page)).visibility).toBe("visible");
      await expect.poll(async () => (await stageState(page)).progress, { timeout: 4000 }).toBeCloseTo(forward[1], 2);

      await scrollToY(page, yEvidence);
      await expect.poll(async () => (await stageState(page)).progress, { timeout: 4000 }).toBeCloseTo(forward[0], 2);
      const s = await stageState(page);
      expect(s.opacity).toBe(1);
      expect(s.active).toBe("true");
      expect(s.rendering).toBe(true);
    });

    test("(f) resizing the viewport while at #features", async ({ page }) => {
      await ready(page, "/?debug");
      await page.locator('a[href="#features"]').first().evaluate((a) => (a as HTMLAnchorElement).click());
      await page.waitForTimeout(1200);
      await expectHiddenAndPaused(page, "before resize");
      await page.setViewportSize({ width: vp.width, height: vp.height - 160 });
      await page.waitForTimeout(600);
      await expectHiddenAndPaused(page, "after resize");
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.waitForTimeout(600);
      await expectHiddenAndPaused(page, "after resize back");
    });

    test.describe("Canvas2D (WebGL forced off)", () => {
      test.beforeEach(async ({ page }) => {
        await page.addInitScript(() => {
          const orig = HTMLCanvasElement.prototype.getContext;
          (HTMLCanvasElement.prototype as unknown as { getContext: unknown }).getContext = function (this: HTMLCanvasElement, type: string, ...rest: unknown[]) {
            if (type === "webgl" || type === "webgl2" || type === "experimental-webgl") return null;
            return (orig as (...a: unknown[]) => unknown).call(this, type, ...rest);
          };
        });
      });

      test("(b) one scrollTo beyond the end", async ({ page }) => {
        await ready(page, "/?debug");
        expect((await stageState(page)).mode).toBe("canvas2d");
        expect((await stageState(page)).rendering).toBe(true);
        await scrollToY(page, await docBottom(page));
        await expectHiddenAndPaused(page, "canvas2d scrollTo bottom");
      });

      test("(d) reload at a fragment", async ({ page }) => {
        await ready(page, "/?debug#features");
        expect((await stageState(page)).mode).toBe("canvas2d");
        await expectLandedOnFeatures(page, "canvas2d goto /#features");
        await page.evaluate(() => document.getElementById("features")?.scrollIntoView({ behavior: "instant" }));
        await expectHiddenAndPaused(page, "canvas2d goto /#features then scroll to it");
      });
    });

    test.describe("reduced motion", () => {
      test.use({ reducedMotion: "reduce" });

      test("(b) one scrollTo beyond the end", async ({ page }) => {
        await ready(page, "/?debug", true);
        expect((await stageState(page)).opacity).toBe(1);
        await scrollToY(page, await docBottom(page));
        await expectHiddenAndPaused(page, "reduced scrollTo bottom");
        await scrollToY(page, 0);
        await expect.poll(async () => (await stageState(page)).opacity, { timeout: 4000 }).toBe(1);
      });

      test("(d) reload at a fragment", async ({ page }) => {
        await ready(page, "/?debug#features", true);
        await expectLandedOnFeatures(page, "reduced goto /#features");
      });
    });
  });
}
