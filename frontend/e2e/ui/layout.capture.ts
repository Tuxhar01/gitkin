import { expect, test, type Page } from "@playwright/test";
import { REPO, mockApi, seedStorage } from "./mocks";

// Phase 14 layout checks (task 82, Requirement 75.4, 75.7, 75.9). Real app through Vite on
// port 4180, every /api/* route mocked, no backend, no LLM.

const VIEWPORTS = [
  { name: "1920x1080", width: 1920, height: 1080 },
  { name: "1440x900", width: 1440, height: 900 },
  { name: "1280x720", width: 1280, height: 720 },
  { name: "768x1024", width: 768, height: 1024 },
  { name: "390x844", width: 390, height: 844 },
];

async function open(page: Page, connected: boolean) {
  await mockApi(page, { repos: connected ? [REPO] : [] });
  if (connected) await seedStorage(page, { activeRepo: REPO.repo_id });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  if (connected) await expect(page.locator(".ingest-summary__line")).toBeVisible();
  else await expect(page.getByLabel("Local repository path")).toBeVisible();
}

const metrics = (page: Page) =>
  page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    iw: window.innerWidth,
    sh: document.documentElement.scrollHeight,
    ih: window.innerHeight,
  }));

for (const vp of VIEWPORTS) {
  test.describe(`layout ${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    for (const connected of [false, true]) {
      const state = connected ? "connected, no turns" : "no repo";
      test(`${vp.name}: no horizontal overflow (${state})`, async ({ page }) => {
        await open(page, connected);
        const m = await metrics(page);
        expect(m.sw).toBeLessThanOrEqual(m.iw);
      });

      if (vp.width >= 900) {
        test(`${vp.name}: no page scroll (${state})`, async ({ page }) => {
          await open(page, connected);
          const m = await metrics(page);
          expect(m.sh).toBeLessThanOrEqual(m.ih + 1);
        });
      }
    }

    if (vp.width >= 900) {
      test(`${vp.name}: expanding Details keeps the voice controls visible`, async ({ page }) => {
        await open(page, true);
        await page.getByRole("button", { name: "Details" }).click();
        const mic = await page.getByRole("button", { name: "Start recording" }).boundingBox();
        expect(mic).not.toBeNull();
        expect(mic!.y).toBeGreaterThanOrEqual(0);
        expect(mic!.y + mic!.height).toBeLessThanOrEqual(vp.height);
        const m = await metrics(page);
        expect(m.sh).toBeLessThanOrEqual(m.ih + 1);
      });
    }
  });
}
