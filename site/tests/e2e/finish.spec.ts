import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// Phase 16, task 98: axe at six viewports, including a mid-transition state, and the Stage hidden
// after the narrative. Validates: Requirements 98.1 to 98.3, 99.7

const VPS = [
  [1920, 1080],
  [1536, 864],
  [1440, 900],
  [1280, 720],
  [768, 1024],
  [390, 844],
] as const;
const NAV = 64;
const KT = 11.6;

async function jump(page: Page, y: number, wait = 700): Promise<void> {
  await page.evaluate((yy) => window.scrollTo({ top: yy, behavior: "instant" }), Math.max(0, Math.round(y)));
  await page.waitForTimeout(wait);
}

async function hard(page: Page, label: string, sink: string[], include?: string): Promise<void> {
  const b = new AxeBuilder({ page });
  const res = await (include ? b.include(include) : b).analyze();
  for (const v of res.violations) {
    if (v.impact === "serious" || v.impact === "critical") sink.push(`${label} ${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
  }
}

for (const [w, h] of VPS) {
  test(`finish ${w}x${h}: axe states and hidden stage after the narrative`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    await page.waitForFunction(() => document.documentElement.classList.contains("scenes-on"), null, { timeout: 20_000 });
    await page.waitForTimeout(800);
    const g = await page.evaluate(() => {
      const top = (id: string): number => {
        let el = document.getElementById(id) as HTMLElement;
        if (el.parentElement?.classList.contains("pin-spacer")) el = el.parentElement;
        return el.getBoundingClientRect().top + scrollY;
      };
      const h = (id: string): number => (document.getElementById(id) as HTMLElement).getBoundingClientRect().height;
      const cardB = (document.querySelector(".answer-card") as HTMLElement).getBoundingClientRect().bottom + scrollY;
      const step = (document.querySelectorAll(".kin-step")[1] as HTMLElement).getBoundingClientRect();
      return {
        wide: document.documentElement.classList.contains("pin-on"),
        t: Object.fromEntries(["forgotten", "evidence", "kin", "how", "features", "proof"].map((i) => [i, top(i)])),
        fh: h("forgotten"),
        eh: h("evidence"),
        cardB,
        step2: step.top + scrollY + step.height / 2,
      };
    });
    const bad: string[] = [];
    const wide = g.wide;
    // Axe is scoped to the section on screen, as quality.spec does: other sections are scrolled away and
    // carry their pre-reveal or faded-out opacity, which is not what a visitor sees.
    const states: Array<[string, number, string[]]> = [
      ["hero", 0, ["#top"]],
      ["ch02-mid", wide ? g.t.forgotten - NAV + 0.55 * h : g.t.forgotten + g.fh / 2 - h / 2, ["#forgotten"]],
      ["ch04-drawn", wide ? g.t.evidence - NAV + 0.93 * 2 * h : g.cardB - h * 0.3, ["#evidence"]],
      ["ch05-step2", wide ? g.t.kin - NAV + (5.3 / KT) * 3.5 * h : g.step2 - h / 2, ["#kin"]],
      // Mid-transition: the Chapter 04 to 05 hand-over (pinned) or the card reveal (narrow).
      ["ch04-to-ch05", wide ? g.t.kin - NAV + 0.03 * 3.5 * h : g.t.evidence + g.eh - h * 0.5, ["#evidence", "#kin"]],
    ];
    for (const [name, y, scopes] of states) {
      await jump(page, y, 900);
      for (const s of scopes) await hard(page, `${name} ${s}`, bad, s);
    }
    for (const id of ["how", "features", "proof"]) {
      await jump(page, g.t[id] - NAV);
      const s = await page.evaluate(() => {
        const cs = getComputedStyle(document.getElementById("stage") as HTMLElement);
        return { opacity: Number(cs.opacity), hidden: cs.visibility === "hidden" };
      });
      expect(s.opacity === 0 || s.hidden, `#stage hidden at ${id}`).toBe(true);
      await hard(page, id, bad, `#${id}`);
    }
    await page.evaluate(() => window.scrollTo({ top: 1e7, behavior: "instant" }));
    await page.locator("footer details.privacy summary").click();
    await page.waitForTimeout(300);
    await hard(page, "footer-expanded", bad, "footer");
    expect(bad).toEqual([]);
  });
}
