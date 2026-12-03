import { expect, test, type Page } from "@playwright/test";

const IDS = ["memory", "forgotten", "conversation", "evidence", "kin"];

async function ready(page: Page): Promise<void> {
  await page.goto("/?debug");
  await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 20_000 });
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  await page.waitForTimeout(500);
}

const scrollTo = async (page: Page, y: number, wait = 900): Promise<void> => {
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
  await page.waitForTimeout(wait);
};

const sectionTop = (page: Page, id: string): Promise<number> =>
  page.evaluate((i) => (document.getElementById(i) as HTMLElement).getBoundingClientRect().top + window.scrollY, id);

test("scrolling the whole narrative logs no console errors and keeps particle progress monotonic", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await ready(page);
  const end = await sectionTop(page, "kin");
  const seen: number[] = [];
  const ys: number[] = [];
  for (let y = 0; y < end; y += 700) ys.push(y);
  ys.push(end + 200);
  for (const y of ys) {
    await scrollTo(page, y, 250);
    seen.push(Number(await page.locator("#stage").getAttribute("data-progress")));
  }
  for (let i = 1; i < seen.length; i++) expect(seen[i]).toBeGreaterThanOrEqual(seen[i - 1] - 1e-9);
  expect(seen[0]).toBe(0);
  expect(seen[seen.length - 1]).toBe(1);
  expect(errors).toEqual([]);
});

test("Chapter 02 words are partly revealed mid-scene", async ({ page }) => {
  await ready(page);
  const top = await sectionTop(page, "forgotten");
  const vh = await page.evaluate(() => innerHeight);
  await scrollTo(page, top - 64 + vh * 0.5, 1500);
  const ops = await page.$$eval("#forgotten .statement .w", (els) => els.map((e) => Number(getComputedStyle(e).opacity)));
  expect(ops.length).toBeGreaterThan(10);
  expect(Math.max(...ops)).toBeGreaterThan(0.9);
  // Unrevealed words rest at opacity 0.55 so even they keep 3:1 contrast (large text).
  expect(Math.min(...ops)).toBeLessThan(0.7);
});

test("Chapter 04 lane strokes draw with scroll", async ({ page }) => {
  await ready(page);
  const top = await sectionTop(page, "evidence");
  const vh = await page.evaluate(() => innerHeight);
  const offsets: number[] = [];
  for (const f of [0.06, 0.2, 0.34]) {
    await scrollTo(page, top - 64 + vh * f, 1500);
    offsets.push(await page.$eval(".eo-lane", (e) => parseFloat(getComputedStyle(e).strokeDashoffset)));
  }
  expect(offsets[0]).toBeGreaterThan(offsets[1]);
  expect(offsets[1]).toBeGreaterThan(offsets[2]);
});

test("no horizontal overflow at 1440 and 390", async ({ page }) => {
  for (const w of [1440, 390]) {
    await page.setViewportSize({ width: w, height: w === 390 ? 844 : 900 });
    await ready(page);
    const end = await sectionTop(page, "kin");
    for (const y of [0, end * 0.3, end * 0.6, end]) {
      await scrollTo(page, y, 300);
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over, `width ${w} at ${y}`).toBeLessThanOrEqual(0);
    }
  }
});

test.describe("reduced motion", () => {
  test.use({ reducedMotion: "reduce" });
  test("all chapter text is fully visible and nothing is pinned", async ({ page }) => {
    await page.goto("/?debug");
    await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 20_000 });
    await page.waitForTimeout(1200);
    expect(await page.locator(".pin-spacer").count()).toBe(0);
    expect(await page.evaluate(() => document.documentElement.classList.contains("scenes-on"))).toBe(false);
    const ops = await page.$$eval(
      "#memory h2, #memory .captions li, #forgotten h2, #forgotten .statement, #conversation .ask, #evidence .ac-claim, #evidence .ac-drop, #kin h2",
      (els) => els.map((e) => Number(getComputedStyle(e).opacity)),
    );
    expect(ops.length).toBeGreaterThan(8);
    for (const o of ops) expect(o).toBe(1);
    for (const id of IDS) await expect(page.locator(`#${id} h2`)).toBeVisible();
  });
});

test.describe("JavaScript disabled", () => {
  test.use({ javaScriptEnabled: false });
  test("statement, captions and the evidence card are visible", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator(".statement")).toBeVisible();
    await expect(page.locator(".captions li").first()).toBeVisible();
    await expect(page.locator(".ac-drop")).toBeVisible();
    await expect(page.locator(".hero-sub")).toBeVisible();
  });
});
