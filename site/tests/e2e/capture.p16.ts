import { test, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";

// Manual capture for task 96, not part of `npx playwright test`. Run with playwright.capture.config.ts.
const OUT = process.env.P16_OUT ?? "scratch/p16/evidence-nav";
mkdirSync(OUT, { recursive: true });

async function ready(page: Page, url = "/?debug"): Promise<void> {
  await page.goto(url);
  await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
  await page.waitForTimeout(1200);
}

for (const [w, h, name] of [
  [1440, 900, "d1440"],
  [1920, 1080, "d1920"],
] as const) {
  test(`connector ${name}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await ready(page);
    const y = await page.evaluate(() => (document.getElementById("evidence") as HTMLElement).getBoundingClientRect().top + window.scrollY - 64 + 0.75 * 2 * innerHeight);
    await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
    await page.waitForTimeout(2400);
    await page.screenshot({ path: `${OUT}/connector-${name}.png` });
  });
}

test("mobile evidence card", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await ready(page);
  const y = await page.evaluate(() => (document.querySelector(".answer-card") as HTMLElement).getBoundingClientRect().top + window.scrollY - 140);
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
  await page.waitForTimeout(1500);
  // Scroll through the unpinned reveal so the card is fully shown.
  await page.evaluate(() => window.scrollBy({ top: 200, behavior: "instant" }));
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/mobile-evidence-card.png` });
});

for (const [w, h, id, name] of [
  [1440, 900, "features", "landing-features-d1440"],
  [390, 844, "how", "landing-how-m390"],
] as const) {
  test(`anchor landing ${name}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await ready(page, `/?debug#${id}`);
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${OUT}/${name}.png` });
  });
}

// ---------------------------------------------------------------------------------------------
// Task 98: final six-viewport capture. Run: npx playwright test -c playwright.capture.config.ts -g "final"
// P16_VP=1440,390 limits viewports; P16_ONLY=<regex> limits shot names; P16_FINAL_OUT changes the folder.
// ---------------------------------------------------------------------------------------------
const FINAL = process.env.P16_FINAL_OUT ?? "scratch/p16/final";
const VPS: ReadonlyArray<readonly [number, number]> = [
  [1920, 1080],
  [1536, 864],
  [1440, 900],
  [1280, 720],
  [768, 1024],
  [390, 844],
];
const only = process.env.P16_ONLY ? new RegExp(process.env.P16_ONLY) : null;
const vpFilter = process.env.P16_VP ? process.env.P16_VP.split(",").map(Number) : null;
const NAV = 64;

interface Geo {
  vh: number;
  wide: boolean;
  nav: number;
  box: Record<string, { top: number; h: number }>;
  steps: number[];
  cardB: number;
  total: number;
}

async function geo(page: Page): Promise<Geo> {
  return page.evaluate(() => {
    const ids = ["top", "memory", "forgotten", "conversation", "evidence", "kin", "how", "features", "proof", "kiro", "launch"];
    const box: Record<string, { top: number; h: number }> = {};
    for (const id of ids) {
      let el = document.getElementById(id) as HTMLElement | null;
      if (!el) continue;
      if (el.parentElement?.classList.contains("pin-spacer")) el = el.parentElement;
      const r = el.getBoundingClientRect();
      box[id] = { top: r.top + scrollY, h: r.height };
    }
    const f = document.querySelector("footer") as HTMLElement;
    const fr = f.getBoundingClientRect();
    box.footer = { top: fr.top + scrollY, h: fr.height };
    const steps = Array.from(document.querySelectorAll(".kin-step")).map((s) => {
      const r = s.getBoundingClientRect();
      return r.top + scrollY + r.height / 2;
    });
    const cardB = (document.querySelector(".answer-card") as HTMLElement).getBoundingClientRect().bottom + scrollY;
    return {
      cardB,
      vh: innerHeight,
      wide: document.documentElement.classList.contains("pin-on"),
      nav: (document.querySelector(".site-header") as HTMLElement).getBoundingClientRect().height,
      box,
      steps,
      total: document.documentElement.scrollHeight,
    };
  });
}

async function stageState(page: Page): Promise<{ opacity: number; hidden: boolean }> {
  return page.evaluate(() => {
    const cs = getComputedStyle(document.getElementById("stage") as HTMLElement);
    return { opacity: Number(cs.opacity), hidden: cs.visibility === "hidden" };
  });
}

async function jump(page: Page, y: number, wait: number): Promise<void> {
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), Math.max(0, Math.round(y)));
  await page.waitForTimeout(wait);
}

/** Every capture position for one viewport. `pin(id, vp, frac)` is a point inside a pin of `vp` viewports. */
function positions(g: Geo): Array<{ name: string; y: number; wait: number; post?: boolean; mid?: boolean }> {
  const { vh, box, wide } = g;
  const top = (id: string): number => box[id].top;
  const pin = (id: string, vp: number, frac: number): number => top(id) - NAV + frac * vp * vh;
  const center = (id: string): number => top(id) + box[id].h / 2 - vh / 2;
  const mid = (id: string, vp: number, frac: number): number => (wide ? pin(id, vp, frac) : center(id));
  const KT = 11.6; // kin timeline length (units); step rests at 2.6, 5.3, 8.0, 10.85
  const kinAt = (i: number): number => (wide ? pin("kin", 3.5, [2.6, 5.3, 8.0, 10.85][i] / KT) : g.steps[i] - vh / 2);
  const out: Array<{ name: string; y: number; wait: number; post?: boolean; mid?: boolean }> = [
    { name: "01-hero", y: 0, wait: 700 },
    { name: "02-ch01-mid", y: mid("memory", 0.8, 0.5), wait: 900 },
    { name: "03-ch02-mid", y: mid("forgotten", 1.1, 0.5), wait: 900 },
    { name: "04-ch03-voice", y: wide ? top("conversation") - NAV + Math.max(0, box.conversation.h - vh) * 0.55 : center("conversation"), wait: 900 },
    { name: "05-ch04-drawn", y: wide ? pin("evidence", 2, 0.93) : g.cardB - vh * 0.3, wait: 1400 },
    { name: "06-kin-step1", y: kinAt(0), wait: 1200 },
    { name: "07-kin-step2", y: kinAt(1), wait: 1200 },
    { name: "08-kin-step3", y: kinAt(2), wait: 1200 },
    { name: "09-kin-step4", y: kinAt(3), wait: 1200 },
    { name: "10-ch05-exit", y: top("how") - vh * 0.85, wait: 800 },
    { name: "11-how", y: top("how") - NAV, wait: 700, post: true },
    { name: "12-features", y: top("features") - NAV, wait: 700, post: true },
    { name: "13-engineering", y: top("proof") - NAV, wait: 700, post: true },
    { name: "14-kiro", y: top("kiro") - NAV, wait: 700, post: true },
    { name: "15-cta", y: top("launch") - NAV - 40, wait: 700, post: true },
    { name: "16-footer", y: 1e7, wait: 700, post: true },
  ];
  if (g.vh === 900 && g.wide) {
    out.push(
      { name: "t1-ch03-to-ch04-a", y: top("evidence") - NAV - 0.5 * vh, wait: 800, mid: true },
      { name: "t1-ch03-to-ch04-b", y: pin("evidence", 2, 0.03), wait: 800, mid: true },
      { name: "t2-ch04-to-ch05-a", y: pin("evidence", 2, 1) + 0.15 * vh, wait: 800, mid: true },
      { name: "t2-ch04-to-ch05-b", y: pin("kin", 3.5, 0.03), wait: 800, mid: true },
    );
  }
  return out;
}

for (const [w, h] of VPS) {
  if (vpFilter && !vpFilter.includes(w)) continue;
  test(`final ${w}x${h}`, async ({ page }) => {
    test.setTimeout(240_000);
    const dir = `${FINAL}/${w}`;
    mkdirSync(dir, { recursive: true });
    await page.setViewportSize({ width: w, height: h });
    await ready(page);
    await page.waitForTimeout(600);
    const g = await geo(page);
    const meta: Record<string, unknown> = { w, h, wide: g.wide, totalPx: g.total, totalVh: +(g.total / h).toFixed(2), stage: {} };
    for (const p of positions(g)) {
      if (only && !only.test(p.name)) continue;
      await jump(page, p.y, p.wait);
      await page.screenshot({ path: `${dir}/${p.name}.png` });
      if (p.post) {
        const s = await stageState(page);
        (meta.stage as Record<string, unknown>)[p.name] = s;
        if (!(s.opacity === 0 || s.hidden)) throw new Error(`#stage visible in ${p.name} at ${w}: ${JSON.stringify(s)}`);
      }
    }
    if (w === 390) {
      await jump(page, 0, 500);
      await page.locator(".nav-toggle").click();
      await page.waitForTimeout(700);
      await page.screenshot({ path: `${dir}/17-menu-open.png` });
    }
    writeFileSync(`${dir}/meta${only ? ".partial" : ""}.json`, JSON.stringify(meta, null, 1));
  });
}

test.describe("final zoom", () => {
  for (const [label, vw, vh, dpr] of [
    ["dpr125", 1440, 900, 1.25],
    ["zoom125", 1152, 720, 1.25],
  ] as const) {
    test(`final zoom ${label}`, async ({ browser }) => {
      test.setTimeout(120_000);
      const ctx = await browser.newContext({ viewport: { width: vw, height: vh }, deviceScaleFactor: dpr, colorScheme: "dark" });
      const page = await ctx.newPage();
      const dir = `${FINAL}/zoom`;
      mkdirSync(dir, { recursive: true });
      await ready(page);
      await page.waitForTimeout(600);
      const g = await geo(page);
      const pick = positions(g).filter((p) => ["01-hero", "07-kin-step2", "11-how"].includes(p.name));
      for (const p of pick) {
        if (only && !only.test(p.name)) continue;
        await jump(page, p.y, p.wait);
        await page.screenshot({ path: `${dir}/${label}-${p.name}.png` });
      }
      await ctx.close();
    });
  }
});
