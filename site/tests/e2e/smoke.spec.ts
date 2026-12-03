import { expect, test } from "@playwright/test";

const CHAPTERS = ["The Memory", "The Forgotten Context", "The Conversation", "The Evidence", "Meet Kin"];

test("loads with no console errors and Launch links resolve", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Memory");
  const expected = process.env.VITE_APP_URL?.trim() || "http://localhost:5173";
  const hrefs = await page.locator("a[data-app-link]").evaluateAll((els) => els.map((e) => (e as HTMLAnchorElement).href));
  expect(hrefs.length).toBeGreaterThanOrEqual(3);
  for (const h of hrefs) expect(new URL(h).href).toBe(new URL(expected).href);
  expect(errors).toEqual([]);
});

test.describe("JavaScript disabled", () => {
  test.use({ javaScriptEnabled: false });
  test("all chapter headings are visible", async ({ page }) => {
    await page.goto("/");
    for (const name of CHAPTERS) await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
    await expect(page.locator(".privacy summary")).toBeVisible();
    await expect(page.locator('a[data-app-link]').first()).toHaveAttribute("href", process.env.VITE_APP_URL?.trim() || "http://localhost:5173");
  });
});

declare global {
  interface Window {
    __gitkinField?: { mode: string; setProgress(p: number): void };
  }
}

test("particle field renders a non-blank canvas with no console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/?formation=evidence");
  await page.waitForFunction(() => window.__gitkinField, null, { timeout: 15_000 });
  await page.waitForTimeout(800);
  const mode = await page.evaluate(() => window.__gitkinField?.mode);
  expect(["webgl", "canvas2d"]).toContain(mode);
  const lit = await page.evaluate(() => {
    const src = document.querySelector<HTMLCanvasElement>("#stage canvas");
    if (!src) return 0;
    // Copy into a 2D canvas so WebGL and Canvas2D buffers read the same way.
    const c = document.createElement("canvas");
    c.width = src.width;
    c.height = src.height;
    const g = c.getContext("2d");
    if (!g) return 0;
    g.drawImage(src, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data;
    let n = 0;
    for (let i = 3; i < d.length; i += 4) if (d[i] > 16) n++;
    return n;
  });
  expect(lit).toBeGreaterThan(500);
  expect(errors).toEqual([]);
});

test.describe("reduced motion", () => {
  test.use({ reducedMotion: "reduce" });
  test("draws one static frame", async ({ page }) => {
    await page.goto("/?debug");
    await page.waitForFunction(() => window.__gitkinField, null, { timeout: 15_000 });
    expect(await page.evaluate(() => window.__gitkinField?.mode)).toBe("static");
  });
});

