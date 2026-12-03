// Manual tool (not part of the test suite): records a smooth scroll through the built site.
// Usage from site/: npm run build && node tools/record.mjs
// Writes .webm files to site/scratch/recording/ (gitignored). Serves dist on port 4300 and stops it.
import { chromium } from "@playwright/test";
import { preview } from "vite";
import { mkdirSync, readdirSync, renameSync, statSync } from "node:fs";
import { join } from "node:path";

const OUT = join(process.cwd(), "scratch", "recording");
mkdirSync(OUT, { recursive: true });

const RUNS = [
  { name: "desktop-1280x720", width: 1280, height: 720, seconds: 50, pause: 2200 },
  { name: "mobile-390x844", width: 390, height: 844, seconds: 25, pause: 1000 },
];

const ONLY = process.argv[2];
if (ONLY) for (let i = RUNS.length - 1; i >= 0; i--) if (!RUNS[i].name.startsWith(ONLY)) RUNS.splice(i, 1);

const server = await preview({ preview: { port: 4300, strictPort: true, host: "localhost" } });
const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
try {
  for (const run of RUNS) {
    const dir = join(OUT, `tmp-${run.name}`);
    const ctx = await browser.newContext({
      viewport: { width: run.width, height: run.height },
      colorScheme: "dark",
      recordVideo: { dir, size: { width: run.width, height: run.height } },
    });
    const page = await ctx.newPage();
    console.log("start", run.name);
    const t0 = Date.now();
    await page.goto("http://localhost:4300/");
    await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20000 }).catch(() => {});
    await page.mouse.move(run.width / 2, run.height / 2);
    await page.waitForTimeout(run.pause);

    const total = await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight);
    const keys = ["forgotten", "conversation", "evidence", "kin", "features", "launch"];
    const pauses = keys.length * run.pause + run.pause;
    const moveMs = Math.max(5000, run.seconds * 1000 - pauses - (Date.now() - t0));
    const pxPerMs = total / moveMs;
    const tick = 20;
    const paused = new Set();
    const keyY = await page.evaluate((ids) => ids.map((id) => {
      const el = document.getElementById(id);
      return el ? el.getBoundingClientRect().top + window.scrollY : Infinity;
    }), keys);
    let y = 0;
    let lastT = Date.now();
    while (y < total) {
      const now = Date.now();
      const dy = Math.max(1, Math.round(pxPerMs * Math.min(250, now - lastT)));
      lastT = now;
      await page.mouse.wheel(0, dy);
      await page.waitForTimeout(tick);
      y = await page.evaluate(() => window.scrollY);
      for (let i = 0; i < keys.length; i++) {
        // Pinned scenes stretch the page, so read the live position of each section.
        const top = await page.evaluate((id) => document.getElementById(id)?.getBoundingClientRect().top ?? 9999, keys[i]);
        if (!paused.has(keys[i]) && top <= run.height * 0.15) {
          paused.add(keys[i]);
          await page.waitForTimeout(run.pause);
          lastT = Date.now();
        }
      }
      void keyY;
    }
    await page.waitForTimeout(run.pause);
    const seconds = ((Date.now() - t0) / 1000).toFixed(1);
    await page.close();
    await ctx.close();
    const file = readdirSync(dir).find((f) => f.endsWith(".webm"));
    if (file) {
      const dest = join(OUT, `${run.name}.webm`);
      renameSync(join(dir, file), dest);
      console.log(`${dest} ~${seconds}s ${(statSync(dest).size / 1048576).toFixed(1)} MB`);
    } else {
      console.log(`no video produced for ${run.name}`);
    }
  }
} finally {
  await browser.close();
  server.httpServer?.closeAllConnections?.();
  await Promise.race([server.close(), new Promise((r) => setTimeout(r, 3000))]);
  process.exit(0);
}
