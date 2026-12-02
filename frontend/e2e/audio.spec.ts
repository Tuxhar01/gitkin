import { expect, test, type Page } from "@playwright/test";

const BAD = /appendBuffer|SourceBuffer|InvalidStateError/i;

interface Rec { events: string[]; errors: string[]; paths: string[]; endedAt: number[] }

async function open(page: Page, noMse = false) {
  const consoleErrors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  page.on("pageerror", (e) => consoleErrors.push(String(e)));
  if (noMse) await page.addInitScript(() => { delete (window as unknown as { MediaSource?: unknown }).MediaSource; });
  await page.goto("/harness/index.html");
  await page.waitForFunction(() => (window as unknown as { ready?: boolean }).ready === true);
  return consoleErrors;
}
const rec = (page: Page) => page.evaluate(() => (window as unknown as { rec: Rec }).rec);
const play = (page: Page, url: string) => page.evaluate((u) => (window as any).playUrl(u), url);
const count = (r: Rec, n: string) => r.events.filter((e) => e === n).length;

function finish(consoleErrors: string[], r: Rec) {
  expect(consoleErrors.filter((e) => BAD.test(e))).toEqual([]);
  expect(r.errors).toEqual([]);
  expect(r.events).not.toContain("error");
}

test("a: single play reaches ended on the MSE path", async ({ page }) => {
  const ce = await open(page);
  expect(await play(page, "/fixtures/kin.mp3")).toBe("resolved");
  const r = await rec(page);
  expect(r.paths).toEqual(["mse"]);
  expect(count(r, "playing")).toBeGreaterThan(0);
  expect(count(r, "ended")).toBe(1);
  expect(r.endedAt[0]).toBeGreaterThan(1);
  finish(ce, r);
});

test("b: two consecutive plays both end", async ({ page }) => {
  const ce = await open(page);
  expect(await play(page, "/fixtures/kin.mp3")).toBe("resolved");
  expect(await play(page, "/fixtures/kin.mp3")).toBe("resolved");
  const r = await rec(page);
  expect(count(r, "ended")).toBe(2);
  expect(r.paths).toEqual(["mse", "mse"]);
  finish(ce, r);
});

test("c: stop mid-play then replay reaches ended", async ({ page }) => {
  const ce = await open(page);
  const first = play(page, "/fixtures/kin-long.mp3");
  await page.waitForFunction(() => (window as any).currentTime() > 0.3);
  await page.evaluate(() => (window as any).stop());
  expect(await first).toBe("resolved");
  expect(await play(page, "/fixtures/kin.mp3")).toBe("resolved");
  const r = await rec(page);
  expect(count(r, "ended")).toBe(1);
  finish(ce, r);
});

test("d: rapid double play, the second supersedes and ends", async ({ page }) => {
  const ce = await open(page);
  const results = await page.evaluate(async () => {
    const w = window as any;
    const a = w.playUrl("/fixtures/kin-long.mp3");
    const b = w.playUrl("/fixtures/kin.mp3");
    return Promise.all([a, b]);
  });
  expect(results[1]).toBe("resolved");
  const r = await rec(page);
  expect(count(r, "ended")).toBe(1);
  finish(ce, r);
});

test("e: slow chunked stream with many small chunks ends", async ({ page }) => {
  const ce = await open(page);
  const res = await page.evaluate(() => (window as any).playChunked("/fixtures/kin.mp3", 512, 5));
  expect(res).toBe("resolved");
  const r = await rec(page);
  expect(r.paths[0]).toBe("mse");
  expect(count(r, "ended")).toBe(1);
  finish(ce, r);
});

test("f: MediaSource removed uses the Blob fallback and ends", async ({ page }) => {
  const ce = await open(page, true);
  expect(await play(page, "/fixtures/kin.mp3")).toBe("resolved");
  const r = await rec(page);
  expect(r.paths).toEqual(["blob"]);
  expect(count(r, "ended")).toBe(1);
  finish(ce, r);
});
