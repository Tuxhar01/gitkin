import { expect, test, type Page } from "@playwright/test";

const SECTIONS = ["memory", "forgotten", "conversation", "evidence", "kin", "how", "features", "proof", "kiro", "launch"];

async function scrollThrough(page: Page): Promise<void> {
  const total = await page.evaluate(() => document.documentElement.scrollHeight);
  const vh = await page.evaluate(() => window.innerHeight);
  for (let y = 0; y < total; y += Math.round(vh * 0.8)) {
    await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
    await page.waitForTimeout(120);
  }
}

test("scrolling the whole page logs no console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/");
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  await scrollThrough(page);
  expect(errors).toEqual([]);
});

test("Chapter 05 showcase image becomes visible", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  const top = await page.evaluate(() => (document.getElementById("kin") as HTMLElement).getBoundingClientRect().top + window.scrollY);
  await page.evaluate((y) => window.scrollTo({ top: y + 900 * 1.2, behavior: "instant" }), top);
  await expect
    .poll(() => page.locator("#kin .kin-shot").evaluateAll((els) => Math.max(...els.map((el) => Number(getComputedStyle(el).opacity)))), { timeout: 8000 })
    .toBeGreaterThan(0.9);
});

test("every visible image has alt text and loads", async ({ page }) => {
  await page.goto("/");
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  const count = await page.locator("img").count();
  expect(count).toBeGreaterThan(5);
  for (let i = 0; i < count; i++) {
    const img = page.locator("img").nth(i);
    expect(((await img.getAttribute("alt")) ?? "").trim().length).toBeGreaterThan(0);
    const rendered = await img.evaluate((el) => (el as HTMLImageElement).offsetParent !== null);
    if (!rendered) continue;
    await img.evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
    await expect.poll(() => img.evaluate((el) => (el as HTMLImageElement).naturalWidth), { timeout: 8000 }).toBeGreaterThan(0);
  }
});

test("features list works by keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  const first = page.locator("#fb-voice");
  const second = page.locator("#fb-contract");
  await first.scrollIntoViewIfNeeded();
  await expect(first).toHaveAttribute("aria-expanded", "true");
  await expect(second).toHaveAttribute("aria-expanded", "false");
  await first.focus();
  await page.keyboard.press("ArrowDown");
  await expect(second).toBeFocused();
  await expect(second).toHaveAttribute("aria-expanded", "true");
  await expect(first).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#fp-contract")).toBeVisible();
});

for (const [w, h] of [[1440, 900], [390, 844]] as const) {
  test(`no horizontal overflow at ${w}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
    await scrollThrough(page);
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    const o = await page.evaluate(() => ({ s: document.documentElement.scrollWidth, c: document.documentElement.clientWidth }));
    expect(o.s).toBeLessThanOrEqual(o.c);
  });
}

test("mobile menu toggle sets aria-expanded", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const t = page.locator(".nav-toggle");
  await expect(t).toBeVisible();
  await t.click();
  await expect(t).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#nav-links")).toBeVisible();
  await t.click();
  await expect(t).toHaveAttribute("aria-expanded", "false");
});

test.describe("reduced motion", () => {
  test.use({ reducedMotion: "reduce" });
  test("every section is visible and no scene state is applied", async ({ page }) => {
    await page.goto("/");
    await page.waitForTimeout(800);
    await expect(page.locator("html")).not.toHaveClass(/scenes-on/);
    for (const id of SECTIONS) {
      const sec = page.locator(`#${id}`);
      await sec.scrollIntoViewIfNeeded();
      await expect(sec).toBeVisible();
      const hidden = await sec.evaluate((el) => {
        const bad = Array.from(el.querySelectorAll<HTMLElement>("h2, h3, p")).filter((n) => n.offsetParent !== null && Number(getComputedStyle(n).opacity) < 0.99);
        return bad.length;
      });
      expect(hidden, `#${id} has faded text`).toBe(0);
    }
    await expect(page.locator('[data-count="699"]')).toHaveText("699");
  });
});

