import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { ANSWER, QUESTION, REPO, SHAS, mockApi, seedStorage, type ApiCall } from "./mocks";

// Interaction, responsive and accessibility checks (task 81). Real app through Vite on
// port 4180, every /api/* route mocked, fixture audio, no backend, no LLM.
// Named *.capture.ts so neither vitest nor the audio e2e config collects it.

const here = dirname(fileURLToPath(import.meta.url));
const KIN_LONG = readFileSync(join(here, "..", "fixtures", "kin-long.mp3"));

const DESKTOP = { width: 1440, height: 900 };
const LAPTOP = { width: 1280, height: 720 };
const NARROW = { width: 390, height: 844 };

const OTHER_REPO = { repo_id: "comet-9f8e7d6c", name: "comet-queue", commit_count: 42 };

const status = (page: Page) => page.locator(".status-indicator[data-status]");
const input = (page: Page) => page.getByLabel("Or type your question");
const stopBtn = (page: Page) => page.getByRole("button", { name: /Stop Kin/ });

async function open(page: Page, opts: Parameters<typeof mockApi>[1], restored = true) {
  const calls = await mockApi(page, opts);
  if (restored) await seedStorage(page, { activeRepo: REPO.repo_id });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  return calls;
}

async function ask(page: Page, q = QUESTION) {
  await expect(input(page)).toBeEnabled();
  await input(page).fill(q);
  await input(page).press("Enter");
  await expect(page.getByLabel("Conversation history")).toBeVisible();
}

/** Serve the long clip so "speaking" lasts long enough to observe and interrupt. */
async function slowTts(page: Page) {
  await page.route(/\/api\/tts\/stream$/, (route) =>
    route.fulfill({ status: 200, contentType: "audio/mpeg", body: KIN_LONG }),
  );
}

const count = (calls: ApiCall[], path: string) => calls.filter((c) => c.path === path).length;

function tenTurns() {
  const turns = Array.from({ length: 10 }, (_, i) => ({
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
// 1. Interaction checks
// ---------------------------------------------------------------------------

test.describe("interactions (1440x900)", () => {
  test.use({ viewport: DESKTOP });

  test("a: typed question gives an answer, timeline and citations", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    await expect(page.getByLabel("Kin response")).toContainText("retry logic started");
    await expect(page.getByLabel("Commit timeline")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Open commit / }).first()).toBeVisible();
  });

  test("b: TTS speaks then idles; Stop returns to idle with no error; Replay only calls TTS", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await slowTts(page);
    // slowTts overrides the mocked TTS route, so count requests at the page level.
    const calls: ApiCall[] = [];
    page.on("request", (r) => {
      const u = new URL(r.url());
      if (u.pathname.startsWith("/api/")) calls.push({ method: r.method(), path: u.pathname });
    });
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "speaking", { timeout: 15_000 });
    // Stop while speaking.
    await expect(stopBtn(page)).toBeEnabled();
    await stopBtn(page).click();
    await expect(status(page)).toHaveAttribute("data-status", "idle");
    await expect(page.getByText(/shown as text only|snag|went wrong/i)).toHaveCount(0);
    await expect(input(page)).toBeEnabled();

    // Replay: TTS only, never the answer endpoint.
    const answers = count(calls, "/api/rag/answer");
    const tts = count(calls, "/api/tts/stream");
    expect(answers).toBe(1);
    await page.getByRole("button", { name: "Replay Kin's answer" }).click();
    await expect(status(page)).toHaveAttribute("data-status", "speaking", { timeout: 15_000 });
    expect(count(calls, "/api/rag/answer")).toBe(answers);
    expect(count(calls, "/api/tts/stream")).toBe(tts + 1);
    await stopBtn(page).click();
    await expect(status(page)).toHaveAttribute("data-status", "idle");
  });

  test("b2: speaking ends on its own and goes idle", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    // The short clip may finish quickly; accept speaking being brief but require idle at the end.
    await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
    await expect(page.getByText(/shown as text only|snag/i)).toHaveCount(0);
  });

  test("c: citation chip opens the drawer, focus moves in, Esc closes and restores focus", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
    const chip = page.getByRole("button", { name: /^View commit 3f9a1c2/ }).first();
    await chip.focus();
    await chip.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest("[role=dialog]"))).toBe(true);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect
      .poll(() => page.evaluate(() => document.activeElement?.getAttribute("aria-label") ?? ""))
      .toMatch(/^View commit 3f9a1c2/);
  });

  test("d: a starter card click posts its prompt", async ({ page }) => {
    await open(page, { repos: [REPO] });
    const bodies: string[] = [];
    page.on("request", (r) => {
      if (r.url().endsWith("/api/rag/answer")) bodies.push(r.postData() ?? "");
    });
    const card = page.getByRole("group", { name: "Starter questions" }).getByRole("button", { name: /Technology Stack/ });
    await expect(bodies).toHaveLength(0);
    await card.click();
    await expect.poll(() => bodies.length).toBe(1);
    expect(bodies[0]).toContain("What languages and frameworks does this repository use?");
    await expect(page.getByLabel("Conversation history")).toBeVisible();
  });

  test("e: Change repository reveals the form; re-ingesting another repo updates pill, summary, turns", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    await expect(page.getByText("1 turn", { exact: true })).toBeVisible();
    await expect(page.getByLabel("Local repository path")).toHaveCount(0);

    await page.getByRole("button", { name: "Change repository" }).click();
    await expect(page.getByLabel("Local repository path")).toBeVisible();

    await page.route(/\/api\/ingest$/, (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ingested: 42, skipped: 0, errors: [],
          repo_id: OTHER_REPO.repo_id, repo_name: OTHER_REPO.name, commit_count: OTHER_REPO.commit_count,
        }),
      }),
    );
    await page.getByLabel("Local repository path").fill("C:\\code\\comet-queue");
    await page.getByRole("button", { name: "Ingest", exact: true }).click();

    const pill = page.locator(".repo-pill");
    await expect(pill).toContainText("comet-queue");
    await expect(pill).toContainText("42 commits");
    await expect(page.locator(".ingest-summary__line")).toHaveText("comet-queue · 42 commits");
    await expect(page.getByText("0 turns", { exact: true })).toBeVisible();
    await expect(page.getByLabel("Conversation history")).toHaveCount(0);
    await expect(page.getByLabel("Local repository path")).toHaveCount(0);
    await expect(page.getByRole("group", { name: "Starter questions" })).toBeVisible();
  });

  test("f: reload restores the connected state with no onboarding flash", async ({ page }) => {
    await mockApi(page, { repos: [REPO] });
    // Records whether "Step 1" ever existed in the DOM during this page load.
    await page.addInitScript(() => {
      const w = window as unknown as { sawStep1: boolean };
      w.sawStep1 = false;
      const check = () => {
        if (document.body?.textContent?.includes("Step 1")) w.sawStep1 = true;
      };
      new MutationObserver(check).observe(document, { subtree: true, childList: true, characterData: true });
      document.addEventListener("DOMContentLoaded", check);
    });
    await page.goto("/");
    // First visit: nothing saved, so onboarding is expected.
    await expect(page.getByRole("heading", { name: /Step 1/ })).toBeVisible();
    await page.getByLabel("Local repository path").fill(REPO.path);
    await page.getByRole("button", { name: "Ingest", exact: true }).click();
    await expect(page.locator(".ingest-summary__line")).toHaveText("orbit-scheduler · 148 commits");
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });

    await page.reload();
    await expect(page.locator(".ingest-summary__line")).toHaveText("orbit-scheduler · 148 commits");
    await expect(page.locator(".repo-pill")).toContainText("orbit-scheduler");
    await expect(page.getByText("1 turn", { exact: true })).toBeVisible();
    await expect(page.getByLabel("Conversation history")).toBeVisible();
    await expect(page.getByLabel("Commit timeline")).toBeVisible();
    await expect(page.getByRole("heading", { name: /Step 1/ })).toHaveCount(0);
    expect(await page.evaluate(() => (window as unknown as { sawStep1: boolean }).sawStep1)).toBe(false);
  });

  test("g: audio error keeps the text answer, the notice, an enabled composer and no raw exception text", async ({ page }) => {
    await open(page, { repos: [REPO], ttsFails: true });
    await ask(page);
    await expect(page.getByLabel("Kin response")).toContainText("retry logic started");
    await expect(page.getByText(/shown as text only/)).toBeVisible();
    await expect(input(page)).toBeEnabled();
    const body = (await page.locator("body").innerText()) ?? "";
    expect(body).not.toMatch(/TypeError|DOMException|Uncaught|HTTP 502|Traceback|\[object|at \w+ \(|stack/i);
  });

  test("h: the transcript scrolls on its own while the composer stays visible", async ({ page }) => {
    await open(page, { repos: [REPO] }, false);
    await seedStorage(page, { activeRepo: REPO.repo_id, turns: tenTurns() });
    await page.reload();
    await expect(page.getByText("10 turns", { exact: true })).toBeVisible();
    const scroll = page.getByTestId("transcript-scroll");
    const dock = page.getByTestId("voice-dock");
    const dims = await scroll.evaluate((el) => ({ sh: el.scrollHeight, ch: el.clientHeight }));
    expect(dims.sh).toBeGreaterThan(dims.ch);
    const before = (await dock.boundingBox())!;
    const vp = page.viewportSize()!;
    expect(before.y).toBeGreaterThanOrEqual(0);
    expect(before.y + before.height).toBeLessThanOrEqual(vp.height);
    await scroll.evaluate((el) => (el.scrollTop = 0));
    await scroll.evaluate((el) => (el.scrollTop = el.scrollHeight));
    const after = (await dock.boundingBox())!;
    expect(after.y).toBeCloseTo(before.y, 0);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
  });

  test("i: the mic button is reachable with the keyboard", async ({ page }) => {
    await open(page, { repos: [REPO] });
    const mic = page.getByRole("button", { name: "Start recording" });
    await expect(mic).toBeEnabled();
    let reached = false;
    for (let i = 0; i < 20 && !reached; i++) {
      await page.keyboard.press("Tab");
      reached = await mic.evaluate((el) => el === document.activeElement);
    }
    expect(reached).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// 2. Responsive and accessibility
// ---------------------------------------------------------------------------

for (const [name, vp] of [["1440x900", DESKTOP], ["1280x720", LAPTOP], ["390x844", NARROW]] as const) {
  test.describe(`responsive ${name}`, () => {
    test.use({ viewport: vp });

    for (const withTurns of [false, true]) {
      test(`${name}: no horizontal overflow, composer/Stop/mic visible (${withTurns ? "10 turns" : "no turns"})`, async ({ page }) => {
        await open(page, { repos: [REPO] }, false);
        await seedStorage(page, {
          activeRepo: REPO.repo_id,
          ...(withTurns ? { turns: tenTurns() } : {}),
        });
        await page.reload();
        await expect(page.locator(".ingest-summary__line")).toBeVisible();
        if (withTurns) await expect(page.getByText("10 turns", { exact: true })).toBeVisible();

        const overflow = await page.evaluate(() => ({
          sw: document.documentElement.scrollWidth,
          iw: window.innerWidth,
          sh: document.documentElement.scrollHeight,
          ih: window.innerHeight,
        }));
        expect(overflow.sw).toBeLessThanOrEqual(overflow.iw);

        const desktop = vp.width >= 900;
        const boxes = {
          composer: await input(page).boundingBox(),
          stop: await stopBtn(page).boundingBox(),
          mic: await page.getByRole("button", { name: "Start recording" }).boundingBox(),
        };
        for (const key of ["composer", "stop"] as const) {
          const b = boxes[key];
          expect(b, key).not.toBeNull();
          // Visible in the viewport without scrolling (the narrow layout uses a fixed dock).
          expect(b!.y, key).toBeGreaterThanOrEqual(0);
          expect(b!.y + b!.height, key).toBeLessThanOrEqual(vp.height);
          expect(b!.x + b!.width, key).toBeLessThanOrEqual(vp.width);
        }
        if (desktop) {
          const m = boxes.mic!;
          expect(m.y).toBeGreaterThanOrEqual(0);
          expect(m.y + m.height).toBeLessThanOrEqual(vp.height);
          expect(overflow.sh).toBeLessThanOrEqual(overflow.ih + 1); // page itself does not scroll
        }
        // No control is covered: the element at each centre is the control (or inside it).
        for (const loc of [input(page), stopBtn(page)]) {
          const covered = await loc.evaluate((el) => {
            const r = el.getBoundingClientRect();
            const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return !(top === el || el.contains(top));
          });
          expect(covered).toBe(false);
        }
      });
    }
  });
}

test.describe("keyboard and focus (1440x900)", () => {
  test.use({ viewport: DESKTOP });

  test("tab order and visible focus from the skip link to Stop", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    await slowTts(page);
    await page.getByRole("button", { name: "Replay Kin's answer" }).waitFor();
    await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
    await page.getByRole("button", { name: "Replay Kin's answer" }).click();
    await expect(status(page)).toHaveAttribute("data-status", "speaking", { timeout: 15_000 });
    await expect(stopBtn(page)).toBeEnabled();

    // Start where a keyboard user starts: the top of the page, skip link first.
    await page.evaluate(() => {
      window.scrollTo(0, 0);
      (document.activeElement as HTMLElement | null)?.blur();
      (document.querySelector(".skip-link") as HTMLElement).focus();
    });
    await page.keyboard.press("Shift"); // keyboard modality, so :focus-visible applies
    const stops: { label: string; outline: number; vis: boolean }[] = [];
    for (let i = 0; i < 60; i++) {
      if (i > 0) await page.keyboard.press("Tab");
      const s = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement;
        if (!el || el === document.body) return null;
        const cs = getComputedStyle(el);
        const label =
          el.getAttribute("aria-label") ||
          (el.id && document.querySelector(`label[for="${el.id}"]`)?.textContent) ||
          el.textContent?.trim().slice(0, 40) ||
          el.tagName;
        return {
          label: label ?? "",
          outline: cs.outlineStyle === "none" ? 0 : parseFloat(cs.outlineWidth),
          vis: el.matches(":focus-visible"),
        };
      });
      if (s) stops.push(s);
      if (s?.label.startsWith("Stop Kin")) break;
    }
    const labels = stops.map((s) => s.label);
    console.log("TAB ORDER:", labels.join(" | "));
    const idx = (re: RegExp) => labels.findIndex((l) => re.test(l));
    const order = [/Skip to main/, /Built with Kiro/, /Details/, /Change repository/, /Start recording/, /View commit|Open commit|Replay/, /Or type|type your question/i, /Stop Kin/].map(idx);
    expect(order.every((i) => i >= 0), `missing stop in ${JSON.stringify(labels)}`).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    for (const s of stops) {
      expect(s.vis, `${s.label} :focus-visible`).toBe(true);
      expect(s.outline, `${s.label} outline width`).toBeGreaterThan(0);
    }
  });

  test("reduced motion: the mic and status have no running animation", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await slowTts(page);
    const check = () =>
      page.evaluate(() => {
        const out: string[] = [];
        const els = document.querySelectorAll(".mic-recorder *, .mic-recorder, .status-indicator, .status-indicator *, .voice-panel__controls, .voice-panel__controls *");
        els.forEach((el) => {
          const cs = getComputedStyle(el);
          const dur = Math.max(0, ...cs.animationDuration.split(",").map((d) => parseFloat(d) * (d.includes("ms") ? 0.001 : 1)));
          if (cs.animationName !== "none" && dur > 0.001) out.push(`${el.className}: ${cs.animationName} ${cs.animationDuration}`);
        });
        return { out, n: els.length };
      });
    expect(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches)).toBe(true);
    let r = await check();
    expect(r.n).toBeGreaterThan(0);
    expect(r.out).toEqual([]);
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "speaking", { timeout: 15_000 });
    r = await check();
    expect(r.out).toEqual([]);
  });
});

// ---------------------------------------------------------------------------
// axe (serious and critical only)
// ---------------------------------------------------------------------------

test.describe("axe (1440x900)", () => {
  test.use({ viewport: DESKTOP });

  async function axe(page: Page) {
    const res = await new AxeBuilder({ page }).analyze();
    const bad = res.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    return bad.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.slice(0, 4).map((n) => `${n.target.join(" ")} :: ${(n.failureSummary ?? "").split("\n").slice(0, 3).join(" ")}`),
    }));
  }

  test("empty state", async ({ page }) => {
    await open(page, { repos: [] }, false);
    expect(await axe(page)).toEqual([]);
  });

  test("connected state with starter cards", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await expect(page.getByRole("group", { name: "Starter questions" })).toBeVisible();
    expect(await axe(page)).toEqual([]);
  });

  test("conversation state", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
    expect(await axe(page)).toEqual([]);
  });

  test("drawer open", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
    await page.getByRole("button", { name: /^View commit 3f9a1c2/ }).first().click();
    await expect(page.getByText("scheduler/retry.py")).toBeVisible();
    expect(await axe(page)).toEqual([]);
  });
});

// ---------------------------------------------------------------------------
// 3. Voice replies, Copy Answer, evidence summary, timeline description (task 85)
// ---------------------------------------------------------------------------

test.describe("voice replies and copy (1440x900)", () => {
  test.use({ viewport: DESKTOP, permissions: ["clipboard-read", "clipboard-write"] });

  test("toggle off: no TTS after an answer; Replay then makes one TTS call; state survives reload", async ({ page }) => {
    await open(page, { repos: [REPO] });
    const calls: ApiCall[] = [];
    page.on("request", (r) => {
      const u = new URL(r.url());
      if (u.pathname.startsWith("/api/")) calls.push({ method: r.method(), path: u.pathname });
    });
    const sw = page.getByRole("switch", { name: "Voice replies" });
    await expect(sw).toHaveAttribute("aria-checked", "true");
    await sw.click();
    await expect(sw).toHaveAttribute("aria-checked", "false");

    await ask(page);
    await expect(page.getByLabel("Kin response")).toContainText("retry logic started");
    await expect(status(page)).toHaveAttribute("data-status", "idle");
    await expect(page.getByText("5 commits cited")).toBeVisible();
    expect(count(calls, "/api/rag/answer")).toBe(1);
    expect(count(calls, "/api/tts/stream")).toBe(0);

    await page.getByRole("button", { name: "Replay Kin's answer" }).click();
    await expect.poll(() => count(calls, "/api/tts/stream")).toBe(1);

    await page.reload();
    await expect(page.getByRole("switch", { name: "Voice replies" })).toHaveAttribute("aria-checked", "false");
  });

  test("Copy shows Copied, puts plain text on the clipboard and makes no API call", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    await expect(status(page)).toHaveAttribute("data-status", "idle", { timeout: 25_000 });
    const calls: ApiCall[] = [];
    page.on("request", (r) => {
      const u = new URL(r.url());
      if (u.pathname.startsWith("/api/")) calls.push({ method: r.method(), path: u.pathname });
    });
    await page.getByRole("button", { name: "Copy Kin's answer" }).click();
    await expect(page.getByTestId("copy-status")).toHaveText("Copied");
    const text = await page.evaluate(() => navigator.clipboard.readText());
    expect(text).toContain("Cited commits:");
    expect(text).toContain("(3f9a1c2)");
    expect(text).not.toContain("[SHA:");
    expect(calls).toEqual([]);
    await expect(page.getByTestId("copy-status")).toHaveText("", { timeout: 4000 });
  });

  test("timeline nodes keep their names and are described by subject and date", async ({ page }) => {
    await open(page, { repos: [REPO] });
    await ask(page);
    const node = page.getByRole("button", { name: "Open commit 3f9a1c2 (introduced, documented)" });
    await expect(node).toHaveAccessibleDescription(/Add fixed-interval retry to job runner.*2023-02-14/);
  });
});
