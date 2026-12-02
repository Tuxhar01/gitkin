import { expect, test, type Page } from "@playwright/test";
import { ANSWER, QUESTION, REPO, SHAS, mockApi, seedStorage } from "./mocks";

// Motion checks (task 86) against the real app on port 4180, every /api/* route mocked.
// Named *.capture.ts so neither vitest nor the audio e2e config collects it.

const DESKTOP = { width: 1440, height: 900 };

const input = (page: Page) => page.getByLabel("Or type your question");

async function open(page: Page) {
  await mockApi(page, { repos: [REPO] });
  await seedStorage(page, { activeRepo: REPO.repo_id });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
}

async function ask(page: Page) {
  await expect(input(page)).toBeEnabled();
  await input(page).fill(QUESTION);
  await input(page).press("Enter");
  await expect(page.getByLabel("Conversation history")).toBeVisible();
}

function seededHistory() {
  const turns = Array.from({ length: 3 }, (_, i) => ({
    turnId: `turn-${i}`,
    repoId: REPO.repo_id,
    question: `${QUESTION} (${i + 1})`,
    answer: ANSWER.text,
    citations: [...SHAS],
    timeline: ANSWER.timeline,
    at: 1_700_000_000_000 + i,
    status: "answered",
    timelineNote: ANSWER.timeline_note,
    unknowns: ANSWER.unknowns,
  }));
  return { repoId: REPO.repo_id, turns };
}

// ---------------------------------------------------------------------------
// Motion enabled
// ---------------------------------------------------------------------------

test.describe("motion enabled (1440x900)", () => {
  test.use({ viewport: DESKTOP, reducedMotion: "no-preference" });

  test("the workspace entrance ends fully visible, in place, and does not shift the transcript", async ({ page }) => {
    await open(page);
    const transcript = page.getByRole("region", { name: "Transcript" });
    // Layout position (offset*) ignores transforms, so any change would be a real layout shift.
    const layout = () =>
      transcript.evaluate((el) => {
        const h = el as HTMLElement;
        return { x: h.offsetLeft, y: h.offsetTop, w: h.offsetWidth, h: h.offsetHeight };
      });
    const mid = await layout();
    await page.waitForTimeout(700);
    await expect(page.locator(".app")).toHaveAttribute("data-entrance", "done");
    const settled = await layout();
    expect(settled).toEqual(mid);
    const states = await page.evaluate(() =>
      Array.from(document.querySelectorAll("[data-enter]")).map((el) => {
        const cs = getComputedStyle(el);
        return { name: el.getAttribute("data-enter"), opacity: cs.opacity, transform: cs.transform };
      }),
    );
    expect(states.length).toBe(5);
    for (const s of states) {
      expect(Number(s.opacity), `opacity ${s.name}`).toBe(1);
      expect(["none", "matrix(1, 0, 0, 1, 0, 0)"], `transform ${s.name}`).toContain(s.transform);
    }
  });

  test("the entrance does not replay after a conversation action", async ({ page }) => {
    await open(page);
    await expect(page.locator(".app")).toHaveAttribute("data-entrance", "done", { timeout: 3000 });
    await ask(page);
    await page.getByRole("button", { name: "History" }).click();
    await expect(page.getByTestId("history-panel")).toBeVisible();
    await expect(page.locator(".app")).toHaveAttribute("data-entrance", "done");
    const running = await page.evaluate(() =>
      document.getAnimations().filter((a) => (a as CSSAnimation).animationName === "gk-enter").length,
    );
    expect(running).toBe(0);
  });

  test("a new answer reveals; a restored turn does not", async ({ page }) => {
    await mockApi(page, { repos: [REPO] });
    await seedStorage(page, { activeRepo: REPO.repo_id, turns: seededHistory() });
    await page.goto("/");
    await expect(page.getByText("3 turns", { exact: true })).toBeVisible();
    await expect(page.locator(".app")).toHaveAttribute("data-entrance", "done", { timeout: 3000 });
    // Restored turns: no origin attribute, no reveal animation on any of their parts.
    expect(await page.locator(".chat-bubble[data-turn-origin]").count()).toBe(0);
    const restoredAnimating = await page.evaluate(() =>
      document.querySelectorAll(".chat-bubble .chat-bubble__turn").length > 0 &&
      Array.from(document.querySelectorAll(".chat-bubble .chat-bubble__turn")).some(
        (el) => getComputedStyle(el).animationName !== "none",
      ),
    );
    expect(restoredAnimating).toBe(false);

    await ask(page);
    const fresh = page.locator('.chat-bubble[data-turn-origin="new"]');
    await expect(fresh).toHaveCount(1);
    // It ends fully visible.
    await expect
      .poll(() => fresh.locator(".chat-bubble__turn").first().evaluate((el) => getComputedStyle(el).opacity))
      .toBe("1");
    expect(await page.locator(".chat-bubble[data-turn-origin]").count()).toBe(1);
  });

  test("history and drawer open, keep the focus checks, and close", async ({ page }) => {
    await open(page);
    await ask(page);
    const trigger = page.getByRole("button", { name: "History" });
    await trigger.focus();
    await trigger.click();
    const panel = page.getByTestId("history-panel");
    await expect(panel).toBeVisible();
    await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest("[data-testid=history-panel]"))).toBe(true);
    // The slide has finished: opacity 1 and no transform.
    await expect.poll(() => panel.evaluate((el) => getComputedStyle(el).opacity)).toBe("1");
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect.poll(() => page.evaluate(() => document.activeElement?.textContent ?? "")).toBe("History");

    const chip = page.getByRole("button", { name: /^View commit 3f9a1c2/ }).first();
    await chip.focus();
    await chip.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest("[role=dialog]"))).toBe(true);
    await expect.poll(() => dialog.evaluate((el) => getComputedStyle(el).opacity)).toBe("1");
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect
      .poll(() => page.evaluate(() => document.activeElement?.getAttribute("aria-label") ?? ""))
      .toMatch(/^View commit 3f9a1c2/);
  });

  test("the transcript shows a bottom edge fade only when content overflows downward", async ({ page }) => {
    await mockApi(page, { repos: [REPO] });
    await seedStorage(page, {
      activeRepo: REPO.repo_id,
      turns: { repoId: REPO.repo_id, turns: Array.from({ length: 10 }, (_, i) => ({ ...seededHistory().turns[0], turnId: `t${i}` })) },
    });
    await page.goto("/");
    const scroll = page.getByTestId("transcript-scroll");
    await expect(page.getByText("10 turns", { exact: true })).toBeVisible();
    // Restored conversation scrolls to the latest turn: content above, none below.
    await expect(scroll).toHaveAttribute("data-fade-top", "true");
    await expect(scroll).toHaveAttribute("data-fade-bottom", "false");
    await scroll.evaluate((el) => (el.scrollTop = 0));
    await expect(scroll).toHaveAttribute("data-fade-top", "false");
    await expect(scroll).toHaveAttribute("data-fade-bottom", "true");
  });
});

// ---------------------------------------------------------------------------
// Reduced motion
// ---------------------------------------------------------------------------

test.describe("reduced motion (1440x900)", () => {
  test.use({ viewport: DESKTOP, reducedMotion: "reduce" });

  /** Longest computed animation or transition duration among the matching elements, in ms. */
  async function longest(page: Page, selector: string) {
    return page.evaluate((sel) => {
      const toMs = (v: string) =>
        Math.max(0, ...v.split(",").map((d) => (d.trim().endsWith("ms") ? parseFloat(d) : parseFloat(d) * 1000)));
      const els = Array.from(document.querySelectorAll(sel));
      let max = 0;
      for (const el of els) {
        const cs = getComputedStyle(el);
        if (cs.animationName !== "none") max = Math.max(max, toMs(cs.animationDuration));
        max = Math.max(max, toMs(cs.transitionDuration));
      }
      return { count: els.length, max };
    }, selector);
  }

  test("entrance, reveal, voice, history and drawer have ~0 animation duration", async ({ page }) => {
    await mockApi(page, { repos: [REPO] });
    await seedStorage(page, { activeRepo: REPO.repo_id });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    const entrance = await longest(page, "[data-enter]");
    expect(entrance.count).toBe(5);
    expect(entrance.max).toBeLessThanOrEqual(1);

    const voice = await longest(page, ".mic-recorder__button, .status-indicator, .status-indicator__dot");
    expect(voice.max).toBeLessThanOrEqual(1);

    await ask(page);
    const reveal = await longest(page, ".chat-bubble, .chat-bubble__turn, .timeline__item");
    expect(reveal.count).toBeGreaterThan(0);
    expect(reveal.max).toBeLessThanOrEqual(1);

    await page.getByRole("button", { name: "History" }).click();
    const history = await longest(page, "[data-testid=history-panel], .history-panel__item");
    expect(history.count).toBeGreaterThan(0);
    expect(history.max).toBeLessThanOrEqual(1);
    await page.keyboard.press("Escape");

    await page.getByRole("button", { name: /^View commit 3f9a1c2/ }).first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    const drawer = await longest(page, ".commit-drawer, .commit-drawer__backdrop");
    expect(drawer.count).toBe(2);
    expect(drawer.max).toBeLessThanOrEqual(1);
  });
});
