import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// Phase 16, task 97: CTA hierarchy, footer disclosures and claim-accuracy copy.
// Validates: Requirements 97.1 to 97.11

const REPO = "https://github.com/Tuxhar01/gitkin";
const APP = process.env.VITE_APP_URL?.trim() || "http://localhost:5173";
const HOSTED = ["true", "1"].includes((process.env.VITE_APP_HOSTED ?? "").trim().toLowerCase());

test.describe("header", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("has exactly the intended links", async ({ page }) => {
    await page.goto("/");
    const links = await page.locator(".site-header a:visible").evaluateAll((els) =>
      els.map((e) => ({ text: (e.textContent ?? "").trim() || e.getAttribute("aria-label") || "", href: e.getAttribute("href") })),
    );
    expect(links.map((l) => l.href)).toEqual(["#top", "#memory", "#features", "#kiro", REPO, APP]);
    expect(links.map((l) => l.text)).toEqual(["GitKin, back to top", "Experience", "Features", "Built with Kiro", "GitKin on GitHub", "Launch GitKin"]);
    await expect(page.getByRole("link", { name: "GitKin on GitHub" })).toHaveAttribute("href", REPO);
  });
});

test.describe("mobile menu", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("offers the same items", async ({ page }) => {
    await page.goto("/");
    await page.locator(".nav-toggle").click();
    const hrefs = await page.locator(".site-header a:visible").evaluateAll((els) => els.map((e) => e.getAttribute("href")));
    expect(hrefs).toEqual(["#top", "#memory", "#features", "#kiro", REPO, APP]);
    await expect(page.locator(".nav-links a", { hasText: "GitHub" })).toBeVisible();
  });
});

test.describe("hero and closing CTAs", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("hero: Launch plus Discover (to #memory), no GitHub link", async ({ page }) => {
    await page.goto("/");
    const hero = page.locator("#top .cta-row a");
    await expect(hero).toHaveCount(2);
    await expect(hero.nth(0)).toHaveText("Launch GitKin");
    await expect(hero.nth(0)).toHaveAttribute("data-app-link", "");
    await expect(hero.nth(1)).toHaveText("Discover the experience");
    await expect(hero.nth(1)).toHaveAttribute("href", "#memory");
    await expect(page.locator("#top a[href*='github.com']")).toHaveCount(0);
    if (HOSTED) {
      await expect(page.locator("#top .launch-note:visible")).toHaveCount(1);
      await expect(page.locator("#top [data-hosted-note]")).toContainText("pallets/itsdangerous");
      await expect(page.locator("#top [data-hosted-note]")).toContainText("677 commits");
      await expect(page.locator("#top [data-local-note]")).toBeHidden();
    } else {
      await expect(page.locator("#top .launch-note:visible")).toContainText("localhost:5173");
      await expect(page.locator("#top [data-hosted-note]")).toBeHidden();
    }
  });

  test("closing: one primary Launch plus the setup guide link", async ({ page }) => {
    await page.goto("/");
    const cta = page.locator("#launch");
    await expect(cta.locator(".cta-row a")).toHaveCount(1);
    await expect(cta.locator(".btn-primary")).toHaveText("Launch GitKin");
    await expect(cta.getByRole("link", { name: "Setup guide" })).toHaveAttribute("href", `${REPO}#local-setup`);
    await expect(cta).toContainText("your own free Groq key");
    await expect(cta).toContainText("local edition");
    await expect(cta.locator(".launch-note:visible")).toHaveCount(1);
    await expect(cta.locator("a[href*='github.com']")).toHaveCount(1);
  });

  test("body repeats no GitHub or README links outside the closing setup guide", async ({ page }) => {
    await page.goto("/");
    const hrefs = await page.locator("main a[href*='github.com']").evaluateAll((els) => els.map((e) => e.getAttribute("href")));
    expect(hrefs).toEqual([`${REPO}#local-setup`]);
  });
});

test.describe("footer", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("links to GitHub, Setup Guide, MIT License and Built with Kiro", async ({ page }) => {
    await page.goto("/");
    const links = page.locator("footer .footer-links a");
    await expect(links).toHaveText(["GitHub", "Setup Guide", "MIT License", "Built with Kiro"]);
    expect(await links.evaluateAll((els) => els.map((e) => e.getAttribute("href")))).toEqual([
      REPO,
      `${REPO}#local-setup`,
      `${REPO}/blob/main/LICENSE`,
      "https://kiro.dev",
    ]);
  });

  test("Data & Privacy opens by keyboard and carries every disclosure", async ({ page }) => {
    await page.goto("/");
    const details = page.locator("footer details.privacy");
    const summary = details.locator("summary");
    await summary.scrollIntoViewIfNeeded();
    await expect(details).not.toHaveAttribute("open", "");
    for (const key of ["Enter", "Space"] as const) {
      await summary.focus();
      await page.keyboard.press(key);
      await expect(details, `${key} opens`).toHaveAttribute("open", "");
      await page.keyboard.press(key);
      await expect(details, `${key} closes`).not.toHaveAttribute("open", "");
    }
    await summary.focus();
    await page.keyboard.press("Enter");
    const text = (await details.innerText()).toLowerCase();
    for (const phrase of ["groq", "audio", "cloudflare workers ai", "gpt-oss-20b", "no provider other than groq receives audio", "edge-tts", "microsoft", "locally", "minilm", "nothing is sent for embeddings", "localstorage", "api keys", "backend/.env", "never committed", "hosted demo", "same data to the same providers"]) {
      expect(text, phrase).toContain(phrase);
    }
    await expect(details.locator("li").first()).toBeVisible();
    await expect(details.locator("li").last()).toBeInViewport();
    await expect(page.locator("footer .footer-meta")).toContainText("MIT");
  });

  for (const state of ["collapsed", "expanded"] as const) {
    test(`axe finds no violations in the footer (${state})`, async ({ page }) => {
      await page.goto("/");
      if (state === "expanded") await page.locator("footer details.privacy summary").click();
      await page.locator("footer").scrollIntoViewIfNeeded();
      const res = await new AxeBuilder({ page }).include("footer").analyze();
      expect(res.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
    });
  }
});

test.describe("copy accuracy", () => {
  test("no absolute claims or old figure wording", async ({ page }) => {
    await page.goto("/");
    const body = await page.locator("body").evaluate((b) => (b as HTMLElement).textContent ?? "");
    expect(body).not.toMatch(/Every answer/i);
    expect(body).not.toMatch(/judge sessions\s*16\s*\/\s*18/i);
    expect(body).not.toMatch(/\b22\/22\b[^.]*\bsustained\b|\bsustained live run\b/i);
    expect(body).not.toMatch(/real commits/i);
    expect(body).toContain("16 of 18 questions handled correctly across three simulated judge sessions");
    expect(body).toContain("22 of 22 consecutive questions in one session, no pacing");
    expect(body).toContain("Single samples on one machine and day. Not guarantees.");
    expect(body).toContain("GitKin app regression suites (recorded at the Phase 17 release)");
    const meta = await page.evaluate(() =>
      ["meta[name=description]", "meta[property='og:description']", "meta[name='twitter:description']"].map((s) => document.querySelector(s)?.getAttribute("content") ?? ""),
    );
    for (const m of meta) {
      expect(m).not.toMatch(/every answer|real commits|verified by the server/i);
      expect(m).toMatch(/evidence-grounded/i);
    }
  });

  test("every target=_blank link has rel noopener", async ({ page }) => {
    await page.goto("/");
    const bad = await page.locator("a[target=_blank]").evaluateAll((els) => els.filter((e) => !(e.getAttribute("rel") ?? "").split(/\s+/).includes("noopener")).map((e) => e.outerHTML));
    expect(bad).toEqual([]);
    const external = await page.locator("a[href^='http']:not([data-app-link])").evaluateAll((els) => els.map((e) => e.getAttribute("rel")));
    for (const rel of external) expect(rel).toContain("noopener");
  });
});
