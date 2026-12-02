import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import { ANSWER, QUESTION, REPO, mockApi, seedStorage, freezeMotion, type MockOptions } from "./mocks";

// Phase 14 screenshots for the eight states in Requirement 84.6. Real app through Vite on
// port 4180, every /api/* route mocked, no backend, no LLM.
// SHOT_SET picks the folder. Unset defaults to "scratch" so a plain run never overwrites
// "phase14-before" (task 82) or "phase14-after" (task 87); set SHOT_SET explicitly for those.
// Named *.capture.ts so neither vitest nor the audio e2e config collects it.

const SET = process.env.SHOT_SET ?? "scratch";
const here = dirname(fileURLToPath(import.meta.url));
const OUT = join(here, "..", "screenshots", SET);
mkdirSync(OUT, { recursive: true });
const KIN_LONG = readFileSync(join(here, "..", "fixtures", "kin-long.mp3"));

const DESKTOP = { width: 1440, height: 900 };
const NARROW = { width: 390, height: 844 };

const FAKE_MIC = {
  args: [
    "--autoplay-policy=no-user-gesture-required",
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
  ],
};

test.use({ launchOptions: FAKE_MIC, permissions: ["microphone"] });

const status = (page: Page) => page.locator(".status-indicator[data-status]");

async function open(page: Page, opts: MockOptions, restored = false) {
  await mockApi(page, opts);
  if (restored) await seedStorage(page, { activeRepo: REPO.repo_id });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await freezeMotion(page);
}

async function shoot(page: Page, name: string, viewportToo = false) {
  await page.screenshot({ path: join(OUT, `${name}.png`), fullPage: true });
  if (viewportToo) await page.screenshot({ path: join(OUT, `${name}-viewport.png`) });
}

async function ask(page: Page) {
  const input = page.getByLabel("Or type your question");
  await expect(input).toBeEnabled();
  await input.fill(QUESTION);
  await input.press("Enter");
  await expect(page.getByLabel("Conversation history")).toBeVisible();
}

async function settle(page: Page) {
  await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
}

test.describe("Phase 14 screenshots, desktop", () => {
  test.use({ viewport: DESKTOP });

  test("01 initial workspace (no repo)", async ({ page }) => {
    await open(page, { repos: [] });
    await shoot(page, "01-initial-workspace", true);
  });

  test("02 connected repo, no turns", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await expect(page.getByRole("group", { name: "Starter questions" })).toBeVisible();
    await shoot(page, "02-connected-no-turns", true);
  });

  test("03a voice: listening", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await page.getByRole("button", { name: "Start recording" }).click();
    await expect(status(page)).toHaveAttribute("data-status", "listening");
    await shoot(page, "03a-voice-listening", true);
  });

  test("03b voice: investigating", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    // Registered last, so it wins over the mock in mockApi: hold the answer for 8 s.
    await page.route(/\/api\/rag\/answer$/, async (route) => {
      await new Promise((r) => setTimeout(r, 8000));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ANSWER) }).catch(() => undefined);
    });
    const input = page.getByLabel("Or type your question");
    await input.fill(QUESTION);
    await input.press("Enter");
    await expect(status(page)).toHaveAttribute("data-status", "investigating");
    await shoot(page, "03b-voice-investigating", true);
  });

  test("03c voice: speaking", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await page.route(/\/api\/tts\/stream$/, (route) =>
      route.fulfill({ status: 200, contentType: "audio/mpeg", body: KIN_LONG }),
    );
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "speaking", { timeout: 15_000 });
    await shoot(page, "03c-voice-speaking", true);
  });

  test("04 conversation history panel open", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await settle(page);
    await page.getByRole("region", { name: "Transcript" }).getByRole("button", { name: "New chat" }).click();
    const input = page.getByLabel("Or type your question");
    await input.fill("Who touched the scheduler most?");
    await input.press("Enter");
    await settle(page);
    await page.getByRole("button", { name: "History", exact: true }).click();
    await expect(page.getByRole("region", { name: "Saved conversations" })).toBeVisible();
    await shoot(page, "04-history-panel-open", true);
  });

  test("04b copy confirmed and voice replies off", async ({ page }) => {
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await open(page, { repos: [REPO] }, true);
    await page.getByRole("switch", { name: "Voice replies" }).click();
    await ask(page);
    await settle(page);
    await page.getByRole("button", { name: "Copy Kin's answer" }).click();
    await expect(page.getByTestId("copy-status")).toContainText("Copied");
    await shoot(page, "04b-copy-confirmed-voice-off", true);
  });
  test("05 active conversation", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await settle(page);
    await shoot(page, "05-active-conversation", true);
  });

  test("06 multi-commit answer with timeline", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await expect(page.getByLabel("Commit timeline")).toBeVisible();
    await settle(page);
    await page.getByLabel("Commit timeline").scrollIntoViewIfNeeded();
    await shoot(page, "06-multi-commit-timeline", true);
    await page.getByLabel("Commit timeline").screenshot({ path: join(OUT, "06-multi-commit-timeline-element.png") });
  });

  test("07 commit forensics drawer", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await settle(page);
    await page.getByRole("button", { name: /^Open commit 3f9a1c2/ }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await expect(page.getByText("scheduler/retry.py")).toBeVisible();
    await shoot(page, "07-commit-drawer", true);
  });
});

test.describe("Phase 14 screenshots, mobile 390x844", () => {
  test.use({ viewport: NARROW });

  test("08 mobile with a conversation", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await settle(page);
    await shoot(page, "08-mobile-conversation", true);
  });

  test("08b mobile, no repo", async ({ page }) => {
    await open(page, { repos: [] });
    await shoot(page, "08b-mobile-empty", true);
  });
});
