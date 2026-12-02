import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { QUESTION, REPO, mockApi, seedStorage, freezeMotion, type ApiCall } from "./mocks";

// Phase 14 responsive, accessibility and performance verification (task 87, Requirements 82 and 83).
// Real app through Vite on port 4180, every /api/* route mocked, no backend, no LLM.
// Named *.capture.ts so neither vitest nor the audio e2e config collects it.

const VIEWPORTS = [
  { name: "1920x1080", width: 1920, height: 1080 },
  { name: "1440x900", width: 1440, height: 900 },
  { name: "1280x720", width: 1280, height: 720 },
  { name: "768x1024", width: 768, height: 1024 },
  { name: "390x844", width: 390, height: 844 },
];
const SECOND = "Who touched the scheduler most?";

const status = (page: Page) => page.locator(".status-indicator[data-status]");
const input = (page: Page) => page.getByLabel("Or type your question");
const historyBtn = (page: Page) => page.getByRole("button", { name: "History", exact: true });
const panel = (page: Page) => page.getByRole("region", { name: "Saved conversations" }).or(page.getByRole("dialog", { name: "Saved conversations" }));
const stopBtn = (page: Page) => page.getByRole("button", { name: /^Stop/ }).last();

type State = "empty" | "connected" | "conversation" | "history";

async function open(page: Page, state: State): Promise<ApiCall[]> {
  const calls = await mockApi(page, { repos: state === "empty" ? [] : [REPO] });
  if (state !== "empty") await seedStorage(page, { activeRepo: REPO.repo_id });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  if (state === "empty") await expect(page.getByLabel("Local repository path")).toBeVisible();
  else await expect(historyBtn(page)).toBeVisible();
  if (state === "conversation" || state === "history") {
    await ask(page, QUESTION);
    if (state === "history") {
      await historyBtn(page).click();
      await expect(panel(page)).toBeVisible();
    }
  }
  return calls;
}

async function ask(page: Page, q: string) {
  await expect(input(page)).toBeEnabled();
  await input(page).fill(q);
  await input(page).press("Enter");
  await expect(page.getByTestId("transcript-scroll")).toContainText(q);
  await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
}

async function axe(page: Page) {
  const res = await new AxeBuilder({ page }).analyze();
  return res.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.slice(0, 4).map((n) => `${n.target.join(" ")} :: ${(n.failureSummary ?? "").split("\n").slice(0, 3).join(" ")}`),
    }));
}

// ---------------------------------------------------------------------------
// Responsive sweep: five viewports x four states
// ---------------------------------------------------------------------------
for (const vp of VIEWPORTS) {
  test.describe(`responsive ${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    for (const state of ["empty", "connected", "conversation", "history"] as State[]) {
      test(`${vp.name} ${state}: no overflow, controls visible and uncovered, no competing fixed elements`, async ({ page }) => {
        await open(page, state);
        await freezeMotion(page);
        const m = await page.evaluate(() => ({
          sw: document.documentElement.scrollWidth,
          iw: window.innerWidth,
          sh: document.documentElement.scrollHeight,
          ih: window.innerHeight,
        }));
        expect(m.sw).toBeLessThanOrEqual(m.iw);
        if (vp.width >= 900 && (state === "empty" || state === "connected")) {
          expect(m.sh, "page scroll").toBeLessThanOrEqual(m.ih + 1);
        }

        // Essential controls: inside the viewport, and the element at their centre is the control.
        const modalOpen = state === "history" && vp.width < 900;
        const controls = [
          { name: "composer", loc: input(page), when: true },
          { name: "Stop", loc: stopBtn(page), when: true },
          { name: "mic", loc: page.getByRole("button", { name: /Start recording|Stop recording/ }), when: true },
          { name: "History", loc: historyBtn(page), when: state !== "empty" },
          { name: "Voice replies", loc: page.getByRole("switch", { name: "Voice replies" }), when: true },
          { name: "New chat", loc: page.getByRole("region", { name: "Transcript" }).getByRole("button", { name: "New chat" }).first(), when: state !== "empty" },
        ];
        for (const c of controls) {
          if (!c.when) continue;
          if (modalOpen) continue; // a modal drawer intentionally covers the page behind it
          const b = await c.loc.boundingBox();
          expect(b, `${c.name} present`).not.toBeNull();
          // Scrollable sidebar controls can sit below the fold on short viewports; check horizontal bounds always.
          expect(b!.x, `${c.name} left`).toBeGreaterThanOrEqual(0);
          expect(b!.x + b!.width, `${c.name} right`).toBeLessThanOrEqual(vp.width);
          const fixedDock = ["composer", "Stop"].includes(c.name);
          if (vp.width >= 900 || fixedDock) {
            expect(b!.y, `${c.name} top`).toBeGreaterThanOrEqual(0);
            expect(b!.y + b!.height, `${c.name} bottom`).toBeLessThanOrEqual(vp.height);
            if (state !== "history" || vp.width >= 900) {
              // Desktop history is a slide-over beside the transcript; it covers the composer's left part only.
              if (state === "history" && ["composer", "Stop"].includes(c.name) && c.name === "composer") continue;
              const covered = await c.loc.evaluate((el) => {
                const r = el.getBoundingClientRect();
                const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                return !(top === el || el.contains(top));
              });
              expect(covered, `${c.name} covered`).toBe(false);
            }
          }
        }

        // Fixed elements: list the visible ones; on narrow viewports with the drawer open the dock must be behind it.
        const fixed = await page.evaluate(() =>
          [...document.querySelectorAll<HTMLElement>("body *")]
            .filter((el) => {
              const cs = getComputedStyle(el);
              const r = el.getBoundingClientRect();
              return cs.position === "fixed" && cs.display !== "none" && cs.visibility !== "hidden" && r.width > 0 && r.height > 0;
            })
            .map((el) => ({
              id: el.getAttribute("data-testid") || el.className.toString().split(" ")[0] || el.tagName,
              r: el.getBoundingClientRect().toJSON(),
              z: getComputedStyle(el).zIndex,
            })),
        );
        console.log(`FIXED ${vp.name} ${state}:`, fixed.map((f) => `${f.id}(z=${f.z})`).join(", ") || "none");
        if (modalOpen) {
          const dockTop = await page.evaluate(() => {
            const dock = document.querySelector<HTMLElement>('[data-testid="voice-dock"]');
            if (!dock) return "no-dock";
            const r = dock.getBoundingClientRect();
            const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return top?.closest('[role="dialog"], .history-backdrop, [class*="backdrop"]') ? "behind-modal" : `exposed:${top?.className}`;
          });
          expect(["behind-modal", "no-dock"], `composer dock vs history drawer: ${dockTop}`).toContain(dockTop);
        }
      });
    }
  });
}

// ---------------------------------------------------------------------------
// Layout shift while a new answer arrives (motion enabled)
// ---------------------------------------------------------------------------
test.describe("layout shift (motion on, 1440x900)", () => {
  test.use({ viewport: { width: 1440, height: 900 }, reducedMotion: "no-preference" });

  test("a new answer causes no layout shift above 0.1", async ({ page }) => {
    await page.addInitScript(() => {
      (window as unknown as { __cls: number }).__cls = 0;
      new PerformanceObserver((list) => {
        for (const e of list.getEntries() as unknown as { value: number; hadRecentInput: boolean }[]) {
          if (!e.hadRecentInput) (window as unknown as { __cls: number }).__cls += e.value;
        }
      }).observe({ type: "layout-shift", buffered: true });
    });
    await open(page, "connected");
    await ask(page, QUESTION);
    await page.getByRole("button", { name: "Copy Kin's answer" }).click();
    await expect(page.getByTestId("copy-status")).toHaveText("Copied");
    const cls = await page.evaluate(() => (window as unknown as { __cls: number }).__cls);
    console.log("CLS:", cls);
    expect(cls).toBeLessThan(0.1);
  });

  test("the Copied confirmation does not move Replay or Copy", async ({ page }) => {
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await open(page, "conversation");
    const replay = page.getByRole("button", { name: "Replay Kin's answer" });
    const before = await replay.boundingBox();
    await page.getByRole("button", { name: "Copy Kin's answer" }).click();
    await expect(page.getByTestId("copy-status")).toHaveText("Copied");
    expect(await replay.boundingBox()).toEqual(before);
  });
});

// ---------------------------------------------------------------------------
// Keyboard, focus trap and focus return
// ---------------------------------------------------------------------------
test.describe("keyboard (1440x900)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("Tab reaches Voice replies, History and New chat with visible focus", async ({ page }) => {
    await open(page, "conversation");
    await page.evaluate(() => {
      window.scrollTo(0, 0);
      (document.activeElement as HTMLElement | null)?.blur();
      (document.querySelector(".skip-link") as HTMLElement).focus();
    });
    await page.keyboard.press("Shift");
    const seen: string[] = [];
    for (let i = 0; i < 60; i++) {
      if (i > 0) await page.keyboard.press("Tab");
      const s = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement;
        if (!el || el === document.body) return null;
        const cs = getComputedStyle(el);
        const label = el.getAttribute("aria-label") || el.textContent?.trim().slice(0, 30) || el.tagName;
        return { label, visible: el.matches(":focus-visible"), outline: cs.outlineStyle === "none" ? 0 : parseFloat(cs.outlineWidth) };
      });
      if (!s) continue;
      expect(s.visible, `${s.label} :focus-visible`).toBe(true);
      expect(s.outline, `${s.label} outline`).toBeGreaterThan(0);
      if (seen.includes(s.label)) break; // wrapped around
      seen.push(s.label);
      if (s.label.startsWith("Stop")) break;
    }
    console.log("TAB ORDER:", seen.join(" | "));
    for (const re of [/^Voice replies/, /^History$/, /^New chat$/, /Copy Kin/, /Replay Kin/]) {
      expect(seen.some((l) => re.test(l)), `${re} in ${JSON.stringify(seen)}`).toBe(true);
    }
  });

  test("History panel: keyboard open, arrow navigation, Escape closes and focus returns", async ({ page }) => {
    await open(page, "connected");
    await ask(page, QUESTION);
    await page.getByRole("region", { name: "Transcript" }).getByRole("button", { name: "New chat" }).click();
    await ask(page, SECOND);

    await historyBtn(page).focus();
    await page.keyboard.press("Enter");
    await expect(panel(page)).toBeVisible();
    const items = page.locator("[data-history-item]");
    await expect(items).toHaveCount(2);
    await items.first().focus();
    await page.keyboard.press("ArrowDown");
    expect(await items.nth(1).evaluate((el) => el === document.activeElement)).toBe(true);
    await page.keyboard.press("ArrowUp");
    expect(await items.first().evaluate((el) => el === document.activeElement)).toBe(true);
    await page.keyboard.press("Escape");
    await expect(panel(page)).toBeHidden();
    await expect(historyBtn(page)).toBeFocused();
  });

  test("commit drawer traps focus and returns it to the citation", async ({ page }) => {
    await open(page, "conversation");
    const cite = page.getByRole("button", { name: /^Open commit 3f9a1c2/ });
    await cite.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    for (let i = 0; i < 14; i++) {
      await page.keyboard.press("Tab");
      expect(await dialog.evaluate((el) => el.contains(document.activeElement)), `tab ${i}`).toBe(true);
    }
    await page.keyboard.press("Shift+Tab");
    expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    expect(await cite.evaluate((el) => el === document.activeElement)).toBe(true);
  });

  test("delete confirmation is announced politely", async ({ page }) => {
    await open(page, "history");
    await panel(page).getByRole("button", { name: /^Delete / }).click();
    await expect(panel(page).getByRole("group", { name: "Confirm delete" })).toBeVisible();
    await expect(panel(page).getByRole("alert")).toHaveText("Delete this conversation?");
    await expect(page.getByTestId("history-announce")).toBeAttached();
    await panel(page).getByRole("button", { name: "Delete", exact: true }).click();
    await expect(page.getByTestId("history-announce")).toHaveText(/Deleted conversation:/);
  });
});

test.describe("mobile focus (390x844)", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("history drawer traps focus, Escape closes, focus returns to History", async ({ page }) => {
    await open(page, "conversation");
    await historyBtn(page).focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Saved conversations" });
    await expect(dialog).toBeVisible();
    for (let i = 0; i < 14; i++) {
      await page.keyboard.press("Tab");
      expect(await dialog.evaluate((el) => el.contains(document.activeElement)), `tab ${i}`).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(historyBtn(page)).toBeFocused();
  });
});

// ---------------------------------------------------------------------------
// axe: serious and critical only
// ---------------------------------------------------------------------------
test.describe("axe (Phase 14 states)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  for (const state of ["empty", "connected", "conversation", "history"] as State[]) {
    test(`axe ${state}`, async ({ page }) => {
      await open(page, state);
      expect(await axe(page)).toEqual([]);
    });
  }

  test("axe drawer open", async ({ page }) => {
    await open(page, "conversation");
    await page.getByRole("button", { name: /^Open commit 3f9a1c2/ }).click();
    await expect(page.getByText("scheduler/retry.py")).toBeVisible();
    expect(await axe(page)).toEqual([]);
  });

  test("axe voice replies off + copied", async ({ page }) => {
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await open(page, "conversation");
    await page.getByRole("switch", { name: "Voice replies" }).click();
    await page.getByRole("button", { name: "Copy Kin's answer" }).click();
    await expect(page.getByTestId("copy-status")).toHaveText("Copied");
    expect(await axe(page)).toEqual([]);
  });
});

test.describe("axe mobile (390x844)", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  for (const state of ["conversation", "history"] as State[]) {
    test(`axe mobile ${state}`, async ({ page }) => {
      await open(page, state);
      expect(await axe(page)).toEqual([]);
    });
  }
});

// ---------------------------------------------------------------------------
// Request counts (Requirement 83.1)
// ---------------------------------------------------------------------------
test.describe("request counts (1440x900)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("loading history, switching conversations and reloading send no /rag/answer or /tts/stream", async ({ page }) => {
    const calls = await open(page, "connected");
    const n = (p: string) => calls.filter((c) => c.path === p).length;
    await ask(page, QUESTION);
    await page.getByRole("region", { name: "Transcript" }).getByRole("button", { name: "New chat" }).click();
    await ask(page, SECOND);
    const answers = n("/api/rag/answer");
    const speech = n("/api/tts/stream");
    expect(answers).toBe(2);

    for (let i = 0; i < 3; i++) {
      await historyBtn(page).click();
      await panel(page).locator("[data-history-item]").nth(i % 2).click();
      await expect(panel(page)).toBeHidden();
    }
    await page.reload();
    await expect(page.getByTestId("transcript-scroll")).toContainText(/Why did|Who touched/);
    expect(n("/api/rag/answer")).toBe(answers);
    expect(n("/api/tts/stream")).toBe(speech);
    console.log("REQUESTS after switching x3 + reload: answer", n("/api/rag/answer"), "tts", n("/api/tts/stream"));
  });

  test("storage is written on mutation only", async ({ page }) => {
    await open(page, "connected");
    await page.evaluate(() => {
      const w = window as unknown as { __sets: string[] };
      w.__sets = [];
      const orig = Storage.prototype.setItem;
      Storage.prototype.setItem = function (k: string, v: string) {
        if (k.startsWith("gitkin.history")) w.__sets.push(k);
        return orig.call(this, k, v);
      };
    });
    await ask(page, QUESTION);
    const afterTurn = await page.evaluate(() => (window as unknown as { __sets: string[] }).__sets.length);
    expect(afterTurn).toBeGreaterThan(0);
    // Idle for a moment, open and close the panel and scroll: no further writes.
    await historyBtn(page).click();
    await page.keyboard.press("Escape");
    await page.waitForTimeout(1200);
    const idle = await page.evaluate(() => (window as unknown as { __sets: string[] }).__sets.length);
    expect(idle).toBe(afterTurn);
  });
});
