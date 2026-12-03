import { test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";

// Manual capture, not part of `npx playwright test`. Run with playwright.capture.config.ts.
const OUT = "scratch/final";
mkdirSync(OUT, { recursive: true });

async function ready(page: Page): Promise<void> {
  await page.goto("/?debug");
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 }).catch(() => undefined);
  await page.waitForTimeout(800);
}

/** Absolute top and height of a section, using its pin-spacer when pinned. */
const box = (page: Page, id: string) =>
  page.evaluate((i) => {
    let el = document.getElementById(i) as HTMLElement;
    if (el.parentElement?.classList.contains("pin-spacer")) el = el.parentElement;
    const r = el.getBoundingClientRect();
    return { top: r.top + window.scrollY, h: r.height };
  }, id);

async function shot(page: Page, name: string, y: number): Promise<void> {
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), Math.max(0, Math.round(y)));
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/${name}.png` });
}

async function at(page: Page, name: string, id: string, frac: number, vh: number): Promise<void> {
  const b = await box(page, id);
  await shot(page, name, b.top + Math.max(0, b.h - vh) * frac);
}

test("desktop 1440", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await ready(page);
  const vh = 900;
  await shot(page, "d01-hero-top", 0);
  await shot(page, "d02-hero-out", 500);
  await at(page, "d03-ch01-mid", "memory", 0.5, vh);
  await at(page, "d04-ch02-mid", "forgotten", 0.5, vh);
  await at(page, "d05-ch03-voice", "conversation", 0.6, vh);
  await at(page, "d06-ch04-mid", "evidence", 0.6, vh);
  await at(page, "d07-ch05-landing", "kin", 0.05, vh);
  await at(page, "d08-ch05-step-a", "kin", 0.45, vh);
  await at(page, "d09-ch05-step-b", "kin", 0.85, vh);
  await at(page, "d10-how", "how", 0.3, vh);
  await at(page, "d11-features", "features", 0.2, vh);
  await at(page, "d12-proof", "proof", 0.2, vh);
  await at(page, "d13-kiro-cta", "kiro", 0.5, vh);
  await shot(page, "d14-footer", 1e7);
});

test("desktop 1920", async ({ page }) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 1920, height: 1080 });
  await ready(page);
  await shot(page, "w01-hero", 0);
  await at(page, "w02-ch05", "kin", 0.45, 1080);
});

test("mobile 390", async ({ page }) => {
  test.setTimeout(90_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await ready(page);
  const vh = 844;
  await shot(page, "m01-hero", 0);
  await at(page, "m02-ch02", "forgotten", 0.5, vh);
  await at(page, "m03-ch03", "conversation", 0.6, vh);
  await at(page, "m04-ch04", "evidence", 0.6, vh);
  await at(page, "m05-ch05", "kin", 0.5, vh);
  await at(page, "m06-features", "features", 0.2, vh);
  await at(page, "m07-proof", "proof", 0.2, vh);
  await shot(page, "m08-footer", 1e7);
  await shot(page, "m09-menu", 0);
  await page.locator(".nav-toggle").click();
  await page.waitForTimeout(600);
  await page.screenshot({ path: `${OUT}/m09-menu.png` });
});
