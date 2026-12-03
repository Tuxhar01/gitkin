import { expect, test, type Page } from "@playwright/test";

// Phase 16, task 96: in-page links and fragment reloads land with the heading under the header,
// and the particle Stage stays hidden after the narrative.

const VIEWPORTS = [
  { name: "1440x900", width: 1440, height: 900, mobile: false },
  { name: "1280x720", width: 1280, height: 720, mobile: false },
  { name: "390x844", width: 390, height: 844, mobile: true },
] as const;
// The header links to memory (Experience), features and kiro. How It Works and Engineering are reached
// through the page itself, so those two are exercised with an in-page anchor (task 97).
const NAV_IDS = ["memory", "how", "features", "proof", "kiro"] as const;
const HEADER_IDS = new Set<string>(["memory", "features", "kiro"]);

async function ready(page: Page, url: string, reduced = false): Promise<void> {
  await page.goto(url);
  await page.waitForFunction(() => (window as unknown as { __gitkinField?: unknown }).__gitkinField, null, { timeout: 20_000 });
  if (!reduced) await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
}

/** Waits until the scroll position stops changing. */
async function settle(page: Page): Promise<void> {
  let last = -1;
  let same = 0;
  for (let i = 0; i < 40 && same < 4; i++) {
    await page.waitForTimeout(150);
    const y = await page.evaluate(() => Math.round(window.scrollY));
    same = y === last ? same + 1 : 0;
    last = y;
  }
}

/** Heading top relative to the header bottom and viewport height. */
const headingBox = (page: Page, id: string): Promise<{ top: number; headerBottom: number; vh: number }> =>
  page.evaluate((i) => {
    const h = document.getElementById(`${i}-title`) as HTMLElement;
    const header = document.querySelector(".site-header") as HTMLElement;
    return { top: h.getBoundingClientRect().top, headerBottom: header.getBoundingClientRect().bottom, vh: window.innerHeight };
  }, id);

async function expectLanded(page: Page, id: string, label: string): Promise<void> {
  const b = await headingBox(page, id);
  expect(b.top, `${label}: heading top ${b.top} under the header (${b.headerBottom})`).toBeGreaterThanOrEqual(b.headerBottom - 0.5);
  expect(b.top, `${label}: heading top ${b.top} within 40% of ${b.vh}`).toBeLessThanOrEqual(b.vh * 0.4);
}

async function expectStageHidden(page: Page, label: string): Promise<void> {
  const state = (): Promise<{ hidden: boolean; active: string | undefined; rendering: boolean }> =>
    page.evaluate(() => {
      const s = document.getElementById("stage") as HTMLElement;
      const cs = getComputedStyle(s);
      const f = (window as unknown as { __gitkinField: { rendering: boolean } }).__gitkinField;
      return { hidden: Number(cs.opacity) === 0 || cs.visibility === "hidden", active: s.dataset.active, rendering: f.rendering };
    });
  await expect.poll(async () => (await state()).hidden, { message: `${label}: stage hidden`, timeout: 4000 }).toBe(true);
  await expect.poll(async () => (await state()).active, { message: `${label}: data-active`, timeout: 4000 }).toBe("false");
  await expect.poll(async () => (await state()).rendering, { message: `${label}: render loop`, timeout: 4000 }).toBe(false);
}

/** Click a nav link; on mobile, through the opened menu. Ids without a header link use an in-page anchor. */
async function clickNav(page: Page, id: string, mobile: boolean): Promise<void> {
  if (!HEADER_IDS.has(id)) {
    await page.evaluate((i) => {
      const a = document.createElement("a");
      a.href = `#${i}`;
      document.body.append(a);
      a.click();
      a.remove();
    }, id);
    return;
  }
  if (mobile) {
    const toggle = page.locator(".nav-toggle");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
  }
  await page.locator(`.nav-links a[href="#${id}"]`).click();
  if (mobile) await expect(page.locator(".nav-toggle")).toHaveAttribute("aria-expanded", "false");
}

for (const vp of VIEWPORTS) {
  test.describe(`anchor navigation, ${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    test("every nav link lands with its heading under the header", async ({ page }) => {
      await ready(page, "/?debug");
      for (const id of NAV_IDS) {
        await clickNav(page, id, vp.mobile);
        await settle(page);
        await expectLanded(page, id, `click #${id}`);
        expect(new URL(page.url()).hash, `hash after #${id}`).toBe(`#${id}`);
        await expect(page.locator(`#${id}-title`)).toBeFocused();
      }
    });

    for (const id of ["features", "how", "kiro"] as const) {
      test(`reload at /#${id} lands on the heading with the stage hidden`, async ({ page }) => {
        await ready(page, `/?debug#${id}`);
        await settle(page);
        await expectLanded(page, id, `goto /#${id}`);
        await expectStageHidden(page, `goto /#${id}`);
      });
    }

    test("back and forward between two anchors", async ({ page }) => {
      await ready(page, "/?debug");
      await clickNav(page, "how", vp.mobile);
      await settle(page);
      await clickNav(page, "features", vp.mobile);
      await settle(page);
      await expectLanded(page, "features", "after features");
      await page.goBack();
      await settle(page);
      expect(new URL(page.url()).hash).toBe("#how");
      await expectLanded(page, "how", "back to #how");
      await page.goForward();
      await settle(page);
      expect(new URL(page.url()).hash).toBe("#features");
      await expectLanded(page, "features", "forward to #features");
    });

    test.describe("reduced motion", () => {
      test.use({ reducedMotion: "reduce" });

      for (const id of ["features", "how", "kiro"] as const) {
        test(`reload at /#${id}`, async ({ page }) => {
          await ready(page, `/?debug#${id}`, true);
          await settle(page);
          await expectLanded(page, id, `reduced goto /#${id}`);
          await expectStageHidden(page, `reduced goto /#${id}`);
        });
      }

      test("nav click lands under the header", async ({ page }) => {
        await ready(page, "/?debug", true);
        await clickNav(page, "proof", vp.mobile);
        await settle(page);
        await expectLanded(page, "proof", "reduced click #proof");
      });
    });
  });
}
