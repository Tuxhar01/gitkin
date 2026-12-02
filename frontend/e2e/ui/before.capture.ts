import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import { QUESTION, REPO, mockApi, seedStorage, freezeMotion, type MockOptions } from "./mocks";

// Screenshots go to e2e/screenshots/<SHOT_SET>/ (default "scratch" so a plain run never overwrites "before" or "after"; set SHOT_SET explicitly for those).
const SET = process.env.SHOT_SET ?? "scratch";
const OUT = join(dirname(fileURLToPath(import.meta.url)), "..", "screenshots", SET);
mkdirSync(OUT, { recursive: true });

const DESKTOP = { width: 1440, height: 900 };
const NARROW = { width: 390, height: 844 };

async function open(page: Page, opts: MockOptions, restored = false) {
  const calls = await mockApi(page, opts);
  if (restored) await seedStorage(page, { activeRepo: REPO.repo_id });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await freezeMotion(page);
  return calls;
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

/** Wait until the answer has finished speaking (Stop disabled again). */
async function settle(page: Page) {
  await expect(page.getByRole("button", { name: /Stop Kin/ })).toBeDisabled({ timeout: 25_000 });
}

test.describe("BEFORE/AFTER screenshots", () => {
  test.use({ viewport: DESKTOP });

  test("01 no repo, empty", async ({ page }) => {
    await open(page, { repos: [] });
    await shoot(page, "01-no-repo-empty");
  });

  test("02 ingesting, mid-request", async ({ page }) => {
    await open(page, { repos: [], ingestDelayMs: 6000 });
    await page.getByLabel("Local repository path").fill(REPO.path);
    await page.getByRole("button", { name: "Ingest" }).click();
    await expect(page.getByRole("button", { name: "Cancel", exact: true })).toBeVisible();
    // Past the 250 ms "validating" phase, before the first 1 s tick: stable text.
    await page.waitForTimeout(500);
    await shoot(page, "02-ingesting");
  });

  test("03 restored repo, no turns", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await expect(page.getByRole("group", { name: "Starter questions" })).toBeVisible();
    await shoot(page, "03-restored-no-turns");
  });

  test("04 conversation with answer, timeline and citations", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await expect(page.getByLabel("Commit timeline")).toBeVisible();
    await settle(page);
    await shoot(page, "04-conversation", true);
  });

  test("05 commit drawer open", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await settle(page);
    await page.getByRole("button", { name: /^Open commit 3f9a1c2/ }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await expect(page.getByText("scheduler/retry.py")).toBeVisible();
    await shoot(page, "05-drawer-open", true);
  });

  test("06 audio error notice (TTS 502)", async ({ page }) => {
    await open(page, { repos: [REPO], ttsFails: true }, true);
    await ask(page);
    await expect(page.getByText(/shown as text only/)).toBeVisible();
    await shoot(page, "06-audio-error", true);
  });
});

test.describe("narrow 390x844", () => {
  test.use({ viewport: NARROW });

  test("07 narrow with a conversation", async ({ page }) => {
    await open(page, { repos: [REPO] }, true);
    await ask(page);
    await settle(page);
    await shoot(page, "07-narrow-conversation", true);
  });

  test("08 narrow, no repo", async ({ page }) => {
    await open(page, { repos: [] });
    await shoot(page, "08-narrow-empty", true);
  });
});
