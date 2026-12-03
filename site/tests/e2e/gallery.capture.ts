import { test, type Locator, type Page } from "@playwright/test";
import { mkdirSync, rmSync, statSync } from "node:fs";
import { basename, isAbsolute, join, relative, resolve } from "node:path";

/**
 * Maintainer-run gallery capture (task 109). NOT part of `npm run test:e2e`: the default config only
 * matches *.spec.ts, and this file is run only with playwright.gallery.config.ts. See GALLERY.md.
 *
 * Inputs (environment):
 *   GITKIN_DEMO_PASSWORD  required. Never logged, never written to disk.
 *   GALLERY_OUT           optional output folder. Default: <repo>/../gitkin-gallery (outside the repository).
 *   GALLERY_SITE_URL      optional, default https://tuxhar01.github.io/gitkin/
 *   GALLERY_APP_URL       optional, default https://gitkin-demo.onrender.com
 *
 * Real inference: at most 2 questions in total (1 normally, a second only if the first cites fewer than
 * 2 commits). Shot 6 replays the answer, which is text-to-speech only. No cookies or storage state are saved.
 */

const SITE_URL = process.env.GALLERY_SITE_URL ?? "https://tuxhar01.github.io/gitkin/";
const APP_URL = process.env.GALLERY_APP_URL ?? "https://gitkin-demo.onrender.com";
const REPO_ROOT = resolve(process.cwd(), "..");
const OUT = resolve(process.env.GALLERY_OUT ?? join(REPO_ROOT, "..", "gitkin-gallery"));
const MAX_BYTES = 5 * 1024 * 1024;
const MAX_QUESTIONS = 2;
const QUESTIONS = [
  "How did the fallback signer evolve over time?",
  "Which commits changed the default fallback signer, and why?",
];

let asked = 0;

function assertSafeOut(): void {
  // A folder inside the repository is allowed only under the git-ignored name `gitkin-gallery`.
  const rel = relative(REPO_ROOT, OUT);
  const inside = rel !== "" && !rel.startsWith("..") && !isAbsolute(rel);
  if (inside && !rel.split(/[\\/]/).includes("gitkin-gallery")) {
    throw new Error("GALLERY_OUT is inside the repository. Use a folder outside it, or one named gitkin-gallery (git-ignored).");
  }
}

async function settle(page: Page, extraMs = 800): Promise<void> {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => undefined);
  await page.waitForTimeout(extraMs);
}

/** Saves a PNG; if it is 5 MB or more, falls back to a JPEG. Returns the file written. */
async function shot(page: Page, name: string): Promise<string> {
  const png = join(OUT, `${name}.png`);
  await page.screenshot({ path: png, scale: "css" });
  if (statSync(png).size < MAX_BYTES) return png;
  rmSync(png);
  const jpg = join(OUT, `${name}.jpg`);
  await page.screenshot({ path: jpg, type: "jpeg", quality: 90, scale: "css" });
  if (statSync(jpg).size >= MAX_BYTES) throw new Error(`${name}: still 5 MB or more as JPEG`);
  console.log(`${name}: PNG was 5 MB or more, saved as JPEG`);
  return jpg;
}

/** Absolute top and height of a section, using its pin-spacer when pinned. */
const box = (page: Page, id: string) =>
  page.evaluate((i) => {
    let el = document.getElementById(i) as HTMLElement;
    if (el.parentElement?.classList.contains("pin-spacer")) el = el.parentElement;
    const r = el.getBoundingClientRect();
    return { top: r.top + window.scrollY, h: r.height };
  }, id);

async function scrollTo(page: Page, id: string, frac: number, vh: number): Promise<void> {
  const b = await box(page, id);
  const y = Math.max(0, Math.round(b.top + Math.max(0, b.h - vh) * frac));
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), y);
}

async function login(page: Page, password: string): Promise<void> {
  const field = page.locator("#demo-password");
  await field.waitFor({ state: "visible", timeout: 150_000 }); // allows a cold start
  try {
    await field.fill(password);
    await page.getByRole("button", { name: "Enter" }).click();
    await page.getByRole("heading", { name: "Transcript" }).waitFor({ state: "visible", timeout: 60_000 });
  } catch {
    // Playwright error text can echo call arguments, so never rethrow the original.
    throw new Error("Login failed (wrong password, throttled, or the page did not reach the workspace).");
  }
}

async function ask(page: Page, question: string): Promise<void> {
  if (asked >= MAX_QUESTIONS) throw new Error("Question budget (2) exhausted");
  asked += 1;
  await page.locator("#typed-question").fill(question);
  await page.getByRole("button", { name: "Ask Kin this question" }).click();
  await page.locator(".chat-bubble__bubble--ghost").first().waitFor({ state: "visible", timeout: 120_000 });
  await page.locator('[data-testid="evidence-summary"]').first().waitFor({ state: "visible", timeout: 120_000 });
}

test("gallery capture", async ({ browser }) => {
  test.setTimeout(900_000);
  assertSafeOut();
  const password = process.env.GITKIN_DEMO_PASSWORD;
  if (!password) throw new Error("Set GITKIN_DEMO_PASSWORD in this PowerShell session (see GALLERY.md).");
  mkdirSync(OUT, { recursive: true });

  // A fresh, in-memory context: no storage state is loaded or saved, no trace, no video.
  const context = await browser.newContext({
    viewport: { width: 1800, height: 1200 },
    deviceScaleFactor: 1,
    colorScheme: "dark",
    acceptDownloads: false,
  });
  const page = await context.newPage();
  const written: string[] = [];

  try {
    // 1. Marketing hero
    await page.goto(SITE_URL, { waitUntil: "load" });
    await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 30_000 }).catch(() => undefined);
    await settle(page, 1500);
    written.push(await shot(page, "01-marketing-hero"));

    // 2. Meet Kin step at rest
    await scrollTo(page, "kin", 0.45, 1200);
    await settle(page, 1500);
    written.push(await shot(page, "02-meet-kin"));

    // 3. Workspace with the preloaded repository after login
    await page.goto(APP_URL, { waitUntil: "load" });
    await login(page, password);
    await page.getByText(/commits/i).first().waitFor({ state: "visible", timeout: 30_000 }).catch(() => undefined);
    await settle(page, 1200);
    written.push(await shot(page, "03-workspace"));

    // 4. Multi-commit answer with citations and timeline (1 question, a 2nd only if under 2 citations)
    await ask(page, QUESTIONS[0]!);
    let badges: Locator = page.getByRole("button", { name: /^View commit / });
    if ((await badges.count()) < 2 && asked < MAX_QUESTIONS) {
      await ask(page, QUESTIONS[1]!);
      badges = page.getByRole("button", { name: /^View commit / });
    }
    if ((await badges.count()) < 1) throw new Error("The answer has no citation badge; nothing to open in Forensics.");
    await page.locator('section[aria-label="Commit timeline"]').last().scrollIntoViewIfNeeded().catch(() => undefined);
    await settle(page, 1500);
    written.push(await shot(page, "04-answer-citations-timeline"));

    // 5. Commit Forensics drawer with highlighted lines
    await badges.last().click();
    const drawer = page.getByRole("dialog");
    await drawer.waitFor({ state: "visible", timeout: 30_000 });
    await drawer.locator("mark.commit-drawer__mark").first().scrollIntoViewIfNeeded({ timeout: 30_000 }).catch(() => undefined);
    await settle(page, 1200);
    written.push(await shot(page, "05-commit-forensics"));
    await page.keyboard.press("Escape");
    await drawer.waitFor({ state: "hidden", timeout: 10_000 });

    // 6. Voice companion while speaking (Replay = text-to-speech only, no inference)
    await page.getByRole("button", { name: "Replay Kin's answer" }).last().click();
    await page.getByText("Kin is speaking…").first().waitFor({ state: "visible", timeout: 45_000 });
    await page.evaluate(() => document.querySelector(".voice-panel__controls")?.scrollIntoView({ block: "center" }));
    await page.waitForTimeout(700);
    written.push(await shot(page, "06-voice-speaking"));

    // 7. Conversation history panel open
    await page.getByRole("button", { name: "History", exact: true }).click();
    await settle(page, 1200);
    written.push(await shot(page, "07-history-panel"));
  } finally {
    await context.close(); // in-memory context, nothing persisted
  }

  console.log(`Saved ${written.length} files to ${OUT} (${asked} real question(s) asked):`);
  for (const f of written) console.log(`  ${basename(f)}  ${(statSync(f).size / 1024).toFixed(0)} KB`);
});
