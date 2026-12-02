import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import { QUESTION, REPO, mockApi, seedStorage, freezeMotion } from "./mocks";

// Conversation history flow (task 84): ask, New chat, ask, open History, switch back, reload and
// restore. Real app through Vite on port 4180, every /api/* route mocked, no backend, no LLM.
// Screenshots are written only when SHOT_SET is set (use SHOT_SET=scratch and delete afterwards).
// Named *.capture.ts so neither vitest nor the audio e2e config collects it.

const SET = process.env.SHOT_SET;
const here = dirname(fileURLToPath(import.meta.url));
const OUT = join(here, "..", "screenshots", SET ?? "scratch");
if (SET) mkdirSync(OUT, { recursive: true });

const DESKTOP = { width: 1440, height: 900 };
const NARROW = { width: 390, height: 844 };
const SECOND = "Who touched the scheduler most?";

const status = (page: Page) => page.locator(".status-indicator[data-status]");
const input = (page: Page) => page.getByLabel("Or type your question");
const historyBtn = (page: Page) => page.getByRole("button", { name: "History", exact: true });
const panel = (page: Page) => page.getByRole("region", { name: "Saved conversations" });
const transcript = (page: Page) => page.getByTestId("transcript-scroll");

async function shoot(page: Page, name: string) {
  if (SET) await page.screenshot({ path: join(OUT, `${name}.png`) });
}

async function ask(page: Page, q: string) {
  await expect(input(page)).toBeEnabled();
  await input(page).fill(q);
  await input(page).press("Enter");
  await expect(transcript(page)).toContainText(q);
  await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
}

async function open(page: Page) {
  const calls = await mockApi(page, { repos: [REPO] });
  await seedStorage(page, { activeRepo: REPO.repo_id });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(historyBtn(page)).toBeVisible();
  await freezeMotion(page);
  return calls;
}

test.describe("history (1440x900)", () => {
  test.use({ viewport: DESKTOP });

  test("ask, New chat, ask, switch back, reload and restore", async ({ page }) => {
    const calls = await open(page);
    const answers = () => calls.filter((c) => c.path === "/api/rag/answer").length;
    const speech = () => calls.filter((c) => c.path === "/api/tts/stream").length;

    await ask(page, QUESTION);
    await page.getByRole("region", { name: "Transcript" }).getByRole("button", { name: "New chat" }).click();
    await expect(page.getByRole("group", { name: "Starter questions" })).toBeVisible();
    await ask(page, SECOND);
    expect(answers()).toBe(2);
    const speechBefore = speech();

    // Opening the panel leaves the two-column layout alone.
    const box = await page.getByRole("region", { name: "Transcript" }).boundingBox();
    await historyBtn(page).click();
    await expect(panel(page)).toBeVisible();
    await expect(historyBtn(page)).toHaveAttribute("aria-expanded", "true");
    expect(await page.getByRole("region", { name: "Transcript" }).boundingBox()).toEqual(box);
    await expect(panel(page).getByRole("button", { name: /^Why did the retry logic/ })).toBeVisible();
    await expect(panel(page).getByRole("button", { name: /^Who touched the scheduler/ })).toHaveAttribute("aria-current", "true");
    await expect(panel(page)).toContainText("Saved in this browser only. Contains repository-derived text.");
    await shoot(page, "history-desktop-open");

    // Switch back to the first conversation: stored turns, saved marker, no new inference or speech.
    await panel(page).getByRole("button", { name: /^Why did the retry logic/ }).click();
    await expect(panel(page)).toBeHidden();
    await expect(historyBtn(page)).toBeFocused();
    await expect(transcript(page)).toContainText(QUESTION);
    await expect(transcript(page)).not.toContainText(SECOND);
    await expect(page.getByTestId("saved-marker")).toContainText("Saved answer ·");
    expect(answers()).toBe(2);
    expect(speech()).toBe(speechBefore);
    await shoot(page, "history-desktop-restored");

    // Reload: the active conversation is restored with zero inference.
    await page.reload();
    await expect(transcript(page)).toContainText(QUESTION);
    await expect(transcript(page)).not.toContainText(SECOND);
    await expect(page.getByTestId("saved-marker")).toBeVisible();
    expect(answers()).toBe(2);

    // Citation of a restored turn still opens the drawer through the commit endpoint.
    await page.getByRole("button", { name: /^View commit 3f9a1c2/ }).first().click();
    await expect(page.getByRole("dialog", { name: "Commit" })).toBeVisible();
    await page.keyboard.press("Escape");
  });

  test("Escape closes the panel and rename and delete work", async ({ page }) => {
    await open(page);
    await ask(page, QUESTION);
    await historyBtn(page).click();
    await page.keyboard.press("Escape");
    await expect(panel(page)).toBeHidden();
    await expect(historyBtn(page)).toBeFocused();

    await historyBtn(page).click();
    await panel(page).getByRole("button", { name: /^Rename / }).click();
    const field = panel(page).getByRole("textbox", { name: /^Rename / });
    await field.fill("Retry history");
    await field.press("Enter");
    await expect(panel(page).getByRole("button", { name: /^Retry history/ })).toBeVisible();

    await panel(page).getByRole("button", { name: /^Delete Retry history/ }).click();
    await expect(panel(page)).toContainText("Delete this conversation?");
    await panel(page).getByRole("button", { name: "Delete", exact: true }).click();
    await expect(panel(page)).toContainText("No saved conversations yet");
    await expect(page.getByRole("group", { name: "Starter questions" })).toBeVisible();
  });
});

test.describe("history (390x844)", () => {
  test.use({ viewport: NARROW });

  test("the panel is a modal drawer that traps focus and closes on Escape", async ({ page }) => {
    await open(page);
    await ask(page, QUESTION);
    await historyBtn(page).click();
    const dialog = page.getByRole("dialog", { name: "Saved conversations" });
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAttribute("aria-modal", "true");
    const fits = await dialog.boundingBox();
    expect(fits!.x).toBeGreaterThanOrEqual(0);
    expect(fits!.x + fits!.width).toBeLessThanOrEqual(NARROW.width);
    await shoot(page, "history-mobile-open");

    for (let i = 0; i < 12; i++) {
      await page.keyboard.press("Tab");
      expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(historyBtn(page)).toBeFocused();
  });
});
