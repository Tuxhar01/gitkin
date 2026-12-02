import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { QUESTION, REPO, mockApi, seedStorage } from "./mocks";

// Short recording of the motion work: entrance, a new answer, history, the commit drawer and
// the voice states. Output: e2e/screenshots/motion/gitkin-motion.webm (git-ignored).

const here = dirname(fileURLToPath(import.meta.url));
const OUT = join(here, "..", "screenshots", "motion");

test("record the motion tour", async ({ browser }) => {
  mkdirSync(OUT, { recursive: true });
  const size = { width: 1280, height: 720 };
  const context = await browser.newContext({
    viewport: size,
    reducedMotion: "no-preference",
    colorScheme: "dark",
    recordVideo: { dir: OUT, size },
  });
  const page = await context.newPage();
  await mockApi(page, { repos: [REPO] });
  await seedStorage(page, { activeRepo: REPO.repo_id });

  await page.goto("http://localhost:4180/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.waitForTimeout(1200); // workspace entrance

  const input = page.getByLabel("Or type your question");
  await input.fill(QUESTION);
  await input.press("Enter");
  await expect(page.getByLabel("Conversation history")).toBeVisible();
  await page.waitForTimeout(1500); // new answer reveal and speaking waveform

  await page.getByRole("button", { name: "History" }).click();
  await page.waitForTimeout(900);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(400);

  await page.getByRole("button", { name: /^View commit 3f9a1c2/ }).first().click();
  await page.waitForTimeout(1000);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(600);

  const video = page.video();
  await context.close();
  await video!.saveAs(join(OUT, "gitkin-motion.webm"));
});
