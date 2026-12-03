import { test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";

// Manual capture for task 97, not part of `npx playwright test`. Run with playwright.capture.config.ts.
const OUT = process.env.P16_OUT ?? "scratch/p16/cta-footer";
mkdirSync(OUT, { recursive: true });

async function ready(page: Page): Promise<void> {
  await page.goto("/?debug");
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  await page.waitForTimeout(1500);
}

for (const [w, h, name] of [
  [1440, 900, "d1440"],
  [390, 844, "m390"],
] as const) {
  test(`cta and footer ${name}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await ready(page);
    await page.screenshot({ path: `${OUT}/${name}-header-hero.png` });
    if (w < 900) {
      await page.locator(".nav-toggle").click();
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${OUT}/${name}-header-menu-open.png`, clip: { x: 0, y: 0, width: w, height: 520 } });
      await page.locator(".nav-toggle").click();
    } else {
      await page.screenshot({ path: `${OUT}/${name}-header.png`, clip: { x: 0, y: 0, width: w, height: 90 } });
    }
    await page.evaluate(() => window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" }));
    await page.waitForTimeout(1500);
    await page.evaluate(() => (document.getElementById("launch") as HTMLElement).scrollIntoView({ block: "start", behavior: "instant" }));
    await page.waitForTimeout(1200);
    await page.screenshot({ path: `${OUT}/${name}-closing-cta.png` });
    await page.evaluate(() => window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" }));
    await page.waitForTimeout(1200);
    await page.screenshot({ path: `${OUT}/${name}-footer-collapsed.png` });
    await page.locator("footer details.privacy summary").click();
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${OUT}/${name}-footer-expanded.png` });
  });
}
