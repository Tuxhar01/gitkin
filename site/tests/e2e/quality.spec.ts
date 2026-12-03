import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { join } from "node:path";

const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
] as const;
const STOPS = ["#top", "#forgotten", "#evidence", "#kin", "#features", "footer.site-footer"];
// Also scan each scroll scene after it has been read (scrubbed reveals complete), not only at its start.
// Their start state is a scrub placeholder (unrevealed text), reported but not asserted.
// Chapter 02 is not scanned at its end: its exit transition fades the pinned statement on purpose.
const END_STOPS = ["#evidence", "#kin"];

async function settle(page: Page): Promise<void> {
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 }).catch(() => undefined);
}

async function scrollToEnd(page: Page, sel: string): Promise<void> {
  const step = 300;
  await page.evaluate(async ([s, st]) => {
    const el = document.querySelector(s as string) as HTMLElement;
    const end = el.getBoundingClientRect().bottom + window.scrollY - window.innerHeight * 0.6;
    for (let y = window.scrollY; y < end; y += st as number) {
      window.scrollTo(0, y);
      await new Promise((r) => setTimeout(r, 16));
    }
    window.scrollTo(0, end);
  }, [sel, step]);
  await page.waitForTimeout(1500);
}

async function scrollTo(page: Page, sel: string): Promise<void> {
  await page.evaluate((s) => {
    const el = document.querySelector(s) as HTMLElement;
    window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY);
  }, sel);
  await page.waitForTimeout(1500);
}

// ---- Accessibility -------------------------------------------------------
for (const vp of VIEWPORTS) {
  test(`axe: 0 serious or critical violations at ${vp.width}x${vp.height}`, async ({ page }) => {
    await page.setViewportSize(vp);
    await page.goto("/");
    await settle(page);
    const report: string[] = [];
    const bad: string[] = [];
    const info: string[] = [];
    for (const sel of STOPS) {
      await scrollTo(page, sel);
      const res = await new AxeBuilder({ page }).include(sel).analyze();
      const hard = res.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
      report.push(`${sel}: total=${res.violations.length} serious/critical=${hard.length}`);
      for (const v of hard) (END_STOPS.includes(sel) ? info : bad).push(`${sel} ${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
    }
    for (const sel of END_STOPS) {
      await scrollToEnd(page, sel);
      const res = await new AxeBuilder({ page }).include(sel).analyze();
      const hard = res.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
      report.push(`${sel} (end): total=${res.violations.length} serious/critical=${hard.length}`);
      for (const v of hard) bad.push(`${sel} end ${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
    }
    console.log(`AXE ${vp.width}x${vp.height}\n  ${report.join("\n  ")}\n  start-of-scene placeholders (not asserted): ${info.join(" ; ") || "none"}`);
    expect(bad).toEqual([]);
  });
}

test("skip link focuses main, one h1, landmarks present", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  const skip = page.locator(".skip-link");
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();
  await page.keyboard.press("Enter");
  await expect.poll(() => page.evaluate(() => document.activeElement?.id)).toBe("main");
  await expect(page.locator("h1")).toHaveCount(1);
  for (const sel of ["header", "nav[aria-label]", "main", "footer"]) await expect(page.locator(sel).first()).toBeAttached();
  expect(await page.locator("main").evaluate((e) => e.tagName)).toBe("MAIN");
});

test("focus ring is visible on nav links, CTAs and feature buttons", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await settle(page);
  const targets = [".nav-links a", "#top .cta-row .btn-primary", "#top .cta-row .btn-ghost", "#features .feat-btn"];
  for (const t of targets) {
    const el = page.locator(t).first();
    await el.scrollIntoViewIfNeeded();
    await page.keyboard.press("Escape");
    await el.focus();
    // :focus-visible only matches keyboard focus; Tab away and back to force it.
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Tab");
    const style = await el.evaluate((e) => {
      const s = getComputedStyle(e);
      return { focused: document.activeElement === e, w: parseFloat(s.outlineWidth), style: s.outlineStyle, shadow: s.boxShadow };
    });
    expect(style.focused, t).toBe(true);
    expect((style.style !== "none" && style.w >= 2) || style.shadow !== "none", t).toBe(true);
  }
});

// ---- Reduced motion ------------------------------------------------------
test.describe("reduced motion", () => {
  test.use({ reducedMotion: "reduce" });
  test("static composition: no pin-spacer, text opaque, no rAF loop, final count-ups", async ({ page }) => {
    await page.addInitScript(() => {
      const w = window as unknown as { __raf: number };
      w.__raf = 0;
      const orig = window.requestAnimationFrame.bind(window);
      window.requestAnimationFrame = (cb) => {
        w.__raf++;
        return orig(cb);
      };
    });
    await page.goto("/?debug");
    await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 15_000 });
    await page.waitForTimeout(500);
    const before = await page.evaluate(() => (window as unknown as { __raf: number }).__raf);
    await page.waitForTimeout(1000);
    const after = await page.evaluate(() => (window as unknown as { __raf: number }).__raf);
    console.log(`REDUCED rAF calls during 1s window: ${after - before} (total ${after})`);
    expect(after - before).toBeLessThanOrEqual(2);
    expect(await page.locator(".pin-spacer").count()).toBe(0);
    const dim = await page.evaluate(() => {
      const out: string[] = [];
      document.querySelectorAll("main h1, main h2, main p, main li, main dd, main dt").forEach((e) => {
        let n: HTMLElement | null = e as HTMLElement;
        while (n && n !== document.body) {
          if (parseFloat(getComputedStyle(n).opacity) < 1) {
            out.push(`${(e as HTMLElement).tagName}.${(e as HTMLElement).className}:${(e.textContent ?? "").slice(0, 30)}`);
            break;
          }
          n = n.parentElement;
        }
      });
      return out;
    });
    expect(dim).toEqual([]);
    expect(await page.evaluate(() => (window as unknown as { __gitkinField: { mode: string } }).__gitkinField.mode)).toBe("static");
    // Count-ups: show their final value without scrolling.
    const counters = await page.evaluate(() =>
      Array.from(document.querySelectorAll("[data-count]")).map((e) => ({ want: (e as HTMLElement).dataset.count, got: (e.textContent ?? "").trim() })),
    );
    console.log(`REDUCED count-ups: ${JSON.stringify(counters)}`);
    for (const c of counters) expect(c.got).toContain(String(c.want));
  });
});

// ---- No JavaScript -------------------------------------------------------
test.describe("JavaScript disabled", () => {
  test.use({ javaScriptEnabled: false });
  test("every section heading and key text is visible, SVG fallback shows", async ({ page }) => {
    await page.goto("/");
    await page.waitForTimeout(2200); // CSS entrance animations (no JS needed) finish
    const heads = await page.locator("main section h1, main section h2").all();
    expect(heads.length).toBeGreaterThanOrEqual(8);
    for (const h of heads) await expect(h).toBeVisible();
    const paras = await page.locator("main section").evaluateAll((els) =>
      els.map((s) => {
        const ok = Array.from(s.querySelectorAll("p, dd, li")).some((p) => {
          const r = (p as HTMLElement).getBoundingClientRect();
          const cs = getComputedStyle(p);
          return (p.textContent ?? "").trim().length >= 30 && r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none" && parseFloat(cs.opacity) > 0;
        });
        return { id: s.id, ok };
      }),
    );
    expect(paras.filter((x) => !x.ok)).toEqual([]);
    await expect(page.locator(".stage-fallback")).toBeVisible();
  });
});

// ---- WebGL failure -------------------------------------------------------
test.describe("WebGL unavailable", () => {
  test("canvas2d fallback renders with no uncaught errors", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    await page.addInitScript(() => {
      const orig = HTMLCanvasElement.prototype.getContext;
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      (HTMLCanvasElement.prototype as any).getContext = function (type: string, ...rest: unknown[]) {
        if (type === "webgl" || type === "webgl2" || type === "experimental-webgl") return null;
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        return (orig as any).call(this, type, ...rest);
      };
    });
    await page.goto("/?debug");
    await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 15_000 });
    await page.waitForTimeout(800);
    expect(await page.evaluate(() => (window as unknown as { __gitkinField: { mode: string } }).__gitkinField.mode)).toBe("canvas2d");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.mouse.wheel(0, 3000);
    await page.waitForTimeout(500);
    expect(errors).toEqual([]);
  });
});

// ---- Responsive ----------------------------------------------------------
for (const [w, h] of [[1920, 1080], [1440, 900], [1280, 720], [768, 1024], [390, 844]] as const) {
  test(`responsive ${w}x${h}: no overflow, nav and Launch usable, hero CTAs in view`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    await settle(page);
    const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
    expect(o.sw).toBeLessThanOrEqual(o.cw);
    const launch = page.locator(".nav-actions a[data-app-link]");
    await expect(launch).toBeVisible();
    await launch.click({ trial: true });
    if (w > 900) {
      await expect(page.locator(".nav-links")).toBeVisible();
    } else {
      await expect(page.locator(".nav-toggle")).toBeVisible();
      await page.locator(".nav-toggle").click({ trial: true });
    }
    for (const sel of ["#top .cta-row .btn-primary", "#top .cta-row .btn-ghost"]) {
      const b = await page.locator(sel).boundingBox();
      expect(b, sel).not.toBeNull();
      expect(b!.y + b!.height, sel).toBeLessThanOrEqual(h);
      expect(b!.x + b!.width, sel).toBeLessThanOrEqual(w);
      await page.locator(sel).click({ trial: true });
    }
  });
}

// ---- Links ---------------------------------------------------------------
test("GitHub links point at the repository", async ({ page }) => {
  await page.goto("/");
  const hrefs = await page.locator("a[href*='github.com']").evaluateAll((els) => els.map((e) => (e as HTMLAnchorElement).href));
  expect(hrefs.length).toBeGreaterThanOrEqual(3);
  for (const h of hrefs) expect(h.startsWith("https://github.com/Tuxhar01/gitkin")).toBe(true);
  for (const sel of [".link-github", "#top .cta-row .btn-ghost"]) {
    expect(await page.locator(sel).first().getAttribute("href")).toBe("https://github.com/Tuxhar01/gitkin");
  }
});

// ---- Performance budget --------------------------------------------------
test("performance budget: initial JS <= 250 kB gzip, three lazy, transfer reported", async ({ page }) => {
  const seen: { url: string; type: string; gz: number; raw: number }[] = [];
  page.on("response", async (r) => {
    try {
      const body = await r.body();
      seen.push({ url: r.url(), type: r.request().resourceType(), gz: gzipSync(body).length, raw: body.length });
    } catch {
      /* redirected or aborted */
    }
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/", { waitUntil: "load" });
  await settle(page);
  await page.waitForTimeout(2500); // idle
  const js = seen.filter((s) => s.type === "script");
  const kb = (n: number) => (n / 1024).toFixed(1);
  const jsGz = js.reduce((a, s) => a + s.gz, 0);
  const total = seen.reduce((a, s) => a + s.gz, 0);
  const byType: Record<string, number> = {};
  for (const s of seen) byType[s.type] = (byType[s.type] ?? 0) + s.gz;
  console.log(`PERF JS loaded before idle (gzip): ${kb(jsGz)} kB\n` + js.map((s) => `  ${s.url.split("/").pop()} ${kb(s.gz)} kB`).join("\n"));
  console.log(`PERF total initial transfer (gzip-estimated): ${kb(total)} kB; by type: ${Object.entries(byType).map(([k, v]) => `${k}=${kb(v)}`).join(", ")}`);
  expect(jsGz).toBeLessThanOrEqual(250 * 1024);

  // three must not live in the entry chunk.
  const dist = join(process.cwd(), "dist");
  const html = readFileSync(join(dist, "index.html"), "utf8");
  const entry = /src="\.\/assets\/(index-[^"]+\.js)"/.exec(html)?.[1];
  expect(entry).toBeTruthy();
  const entryText = readFileSync(join(dist, "assets", entry!), "utf8");
  expect(entryText).not.toMatch(/WebGLRenderer|WebGLProgram/);
  expect(html).not.toMatch(/modulepreload[^>]*three/);
  const threeFile = readdirSync(join(dist, "assets")).find((f) => f.startsWith("three"));
  expect(threeFile).toBeTruthy();
  expect(gzipSync(readFileSync(join(dist, "assets", threeFile!))).length).toBeGreaterThan(0);
  // Total transfer sanity: a marketing page with lazy images should stay under 2 MB at load.
  expect(total).toBeLessThanOrEqual(2 * 1024 * 1024);
});

test("render loop pauses when the tab is hidden", async ({ page }) => {
  await page.goto("/?debug");
  await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 15_000 });
  const mode = await page.evaluate(() => (window as unknown as { __gitkinField: { mode: string } }).__gitkinField.mode);
  test.skip(mode === "static", "static mode has no loop");
  await page.evaluate(() => {
    const w = window as unknown as { __raf: number };
    w.__raf = 0;
    const orig = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (cb) => {
      // GSAP keeps its own ticker; only the particle engine loop is under test.
      if (!/gsap|ScrollTrigger/.test(new Error().stack ?? "")) w.__raf++;
      return orig(cb);
    };
    Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.waitForTimeout(300);
  const a = await page.evaluate(() => (window as unknown as { __raf: number }).__raf);
  await page.waitForTimeout(1000);
  const b = await page.evaluate(() => (window as unknown as { __raf: number }).__raf);
  console.log(`HIDDEN rAF calls in 1s while hidden: ${b - a}`);
  expect(b - a).toBeLessThanOrEqual(2);
});
