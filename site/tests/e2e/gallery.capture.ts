import { expect, test, type Locator, type Page } from "@playwright/test";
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
  "How did fallback signer support evolve over time?",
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

/** Short, sanitized reason text: first line only, URL query strings removed, bounded length. */
function clean(text: string): string {
  return text.split("\n")[0]!.replace(/(https?:\/\/[^\s?#]+)[?#]\S*/g, "$1").replace(/\?\S*/g, "").slice(0, 160);
}

function fail(stage: string, message: string): never {
  throw new Error(`[gallery:${stage}] ${message}`);
}

async function workspaceVisible(page: Page): Promise<boolean> {
  return page.locator('section[aria-label="Transcript"]').isVisible().catch(() => false);
}

/**
 * Logs in through four separately reported stages. Playwright error text from calls that carry the
 * password is never forwarded, and the password, request body and cookies are never logged.
 */
async function login(page: Page, password: string): Promise<void> {
  const field = page.locator("#demo-password");

  // Stage app-load: allow a cold start (about 180 s) while the app shows "Waking up the demo...".
  let needLogin = false;
  const deadline = Date.now() + 180_000;
  for (;;) {
    if (await field.isVisible().catch(() => false)) {
      needLogin = true;
      break;
    }
    if (await workspaceVisible(page)) break; // already signed in
    if (Date.now() > deadline) fail("app-load", "App did not show the login screen (cold start or service unavailable).");
    await page.waitForTimeout(1_000);
  }

  if (needLogin) {
    // Stage submit
    const button = page.locator('form.demo-gate__form button[type="submit"]');
    try {
      await field.fill(password);
      await expect(button).toBeEnabled({ timeout: 15_000 });
    } catch {
      fail("submit", "Could not fill the password field or the Enter button stayed disabled.");
    }

    // Stage auth-response: the listener starts before the click.
    const responsePromise = page
      .waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/api/demo/login"), { timeout: 60_000 })
      .catch(() => null);
    try {
      await button.click({ timeout: 15_000 });
    } catch {
      fail("submit", "Could not click the Enter button.");
    }
    const response = await responsePromise;
    if (response === null) fail("auth-response", "No response from /api/demo/login within 60 s.");
    const status = response.status();
    if (status === 401) fail("auth-response", "Login rejected: wrong password.");
    if (status === 429) {
      const seconds = Number(response.headers()["retry-after"]);
      const wait = Number.isFinite(seconds) && seconds > 0 ? `${Math.ceil(seconds / 60)} minute(s)` : "a few minutes";
      fail("auth-response", `Login throttled: wait ${wait}.`);
    }
    if (status === 403) fail("auth-response", "Origin rejected.");
    if (status === 503) fail("auth-response", "Demo not ready.");
    if (status !== 200) fail("auth-response", `Login failed with status ${status}.`);
  }

  // Stage workspace
  try {
    await page.locator('section[aria-label="Transcript"]').waitFor({ state: "visible", timeout: 60_000 });
    await expect(page.locator("#typed-question")).toBeEnabled({ timeout: 60_000 });
  } catch {
    const note = await page.locator('section[aria-label="Demo repository"]').isVisible().catch(() => false);
    if (!note) fail("workspace", "Signed in, but the workspace did not appear.");
  }
}

async function ask(page: Page, question: string): Promise<void> {
  if (asked >= MAX_QUESTIONS) fail("ask", "Question budget (2) exhausted");
  asked += 1;
  const input = page.locator("#typed-question");
  const bubbles = page.locator(".chat-bubble__bubble--ghost");
  const summaries = page.locator('[data-testid="evidence-summary"]');
  try {
    await expect(input).toBeEnabled({ timeout: 60_000 });
    const bubblesBefore = await bubbles.count();
    const summariesBefore = await summaries.count();
    await input.fill(question);
    await page.getByRole("button", { name: "Ask Kin this question" }).click({ timeout: 15_000 });
    await expect(bubbles).not.toHaveCount(bubblesBefore, { timeout: 120_000 }); // a NEW Kin bubble
    try {
      await expect(summaries).not.toHaveCount(summariesBefore, { timeout: 120_000 });
    } catch {
      // A refusal has no evidence summary: accept it when the new bubble has text.
      const text = ((await bubbles.last().innerText().catch(() => "")) || "").trim();
      if (text === "") throw new Error("empty");
      console.warn("[gallery:ask] warning: no evidence summary; continuing with the bubble text (possible refusal).");
    }
  } catch (err) {
    if (err instanceof Error && err.message.startsWith("[gallery:")) throw err;
    fail("ask", `No answer appeared (${clean(err instanceof Error ? err.message : "unknown")}).`);
  }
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
    const timeline = page.locator('section[aria-label="Commit timeline"]');
    if ((await timeline.count()) > 0) await timeline.last().scrollIntoViewIfNeeded().catch(() => undefined);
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

    // 6. Voice companion while speaking. Voice replies are on by default, so Kin may already be speaking.
    const speaking = page.getByText("Kin is speaking…").first();
    let isSpeaking = await speaking.isVisible().catch(() => false);
    if (!isSpeaking) {
      const replay = page.getByRole("button", { name: "Replay Kin's answer" }).last();
      try {
        await expect(replay).toBeEnabled({ timeout: 60_000 });
        await replay.click({ timeout: 15_000 });
        await speaking.waitFor({ state: "visible", timeout: 45_000 });
        isSpeaking = true;
      } catch {
        console.warn("[gallery:voice] warning: Kin never showed the speaking state; saving 06-voice-companion instead.");
      }
    }
    await page.evaluate(() => document.querySelector(".voice-panel__controls")?.scrollIntoView({ block: "center" }));
    await page.waitForTimeout(700);
    written.push(await shot(page, isSpeaking ? "06-voice-speaking" : "06-voice-companion"));

    // 7. Conversation history panel open (the drawer is closed above)
    await page.getByRole("button", { name: "History", exact: true }).click({ timeout: 15_000 });
    await page.getByRole("heading", { name: "Saved conversations" }).waitFor({ state: "visible", timeout: 15_000 });
    await settle(page, 1200);
    written.push(await shot(page, "07-history-panel"));  } finally {
    await context.close(); // in-memory context, nothing persisted
  }

  console.log(`Saved ${written.length} files to ${OUT} (${asked} real question(s) asked):`);
  for (const f of written) console.log(`  ${basename(f)}  ${(statSync(f).size / 1024).toFixed(0)} KB`);
});
