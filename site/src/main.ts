import { APP_URL, SHOW_LOCAL_NOTE } from "./config";
import { initCountUp } from "./lib/countup.ts";
import { wireAnchors, syncHeaderVar } from "./lib/anchors.ts";
import { initFeatures } from "./lib/features.ts";
import { WIDE_QUERY } from "./scenes/plan.ts";
import { bindStage, type StageBinding } from "./scenes/stage.ts";
import type { ParticleField } from "./engine/particleField.ts";

const root = document.documentElement;
const mq = window.matchMedia("(prefers-reduced-motion: reduce)");

function applyMotionClass(): void {
  root.classList.add("js");
  root.classList.toggle("reduced-motion", mq.matches);
  root.classList.toggle("motion", !mq.matches);
}

/** Point every Launch link at App_URL. The static HTML already carries the default. */
function applyAppUrl(): void {
  document.querySelectorAll<HTMLAnchorElement>("a[data-app-link]").forEach((a) => {
    a.href = APP_URL;
  });
  document.querySelectorAll<HTMLElement>("[data-app-url-text]").forEach((el) => {
    el.textContent = APP_URL;
  });
  // The note says Launch opens a locally running GitKin. A hosted build hides it.
  if (!SHOW_LOCAL_NOTE) {
    document.querySelectorAll<HTMLElement>("[data-local-note]").forEach((el) => el.setAttribute("hidden", ""));
    // A hosted build shows the hosted-demo note in its place.
    document.querySelectorAll<HTMLElement>("[data-hosted-note]").forEach((el) => el.removeAttribute("hidden"));
  }
}

/** Mobile menu: the toggle flips aria-expanded and the header's menu-open class; Escape closes it. */
function wireNavToggle(): void {
  const header = document.querySelector<HTMLElement>(".site-header");
  const btn = header?.querySelector<HTMLButtonElement>(".nav-toggle");
  if (!header || !btn) return;
  const setOpen = (open: boolean): void => {
    btn.setAttribute("aria-expanded", String(open));
    header.classList.toggle("menu-open", open);
  };
  btn.addEventListener("click", () => setOpen(btn.getAttribute("aria-expanded") !== "true"));
  header.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => setOpen(false)));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && btn.getAttribute("aria-expanded") === "true") {
      setOpen(false);
      btn.focus();
    }
  });
}
/** Opening Data & Privacy at the bottom of the page grows the footer below the fold: bring it into view. */
function wirePrivacy(): void {
  const d = document.querySelector<HTMLDetailsElement>("details.privacy");
  d?.addEventListener("toggle", () => {
    if (d.open) (d.closest("footer") ?? d).scrollIntoView({ block: "end", behavior: "auto" });
  });
}
applyMotionClass();
mq.addEventListener("change", applyMotionClass);
applyAppUrl();
syncHeaderVar(document);
window.addEventListener("resize", () => syncHeaderVar(document));
window.addEventListener("load", () => syncHeaderVar(document));
const anchors = wireAnchors(document, window, () => mq.matches);
wireNavToggle();
wirePrivacy();
initFeatures(document, window.matchMedia(WIDE_QUERY));
let destroyCountUp = initCountUp(document, { reduced: mq.matches });
mq.addEventListener("change", () => {
  destroyCountUp();
  destroyCountUp = initCountUp(document, { reduced: mq.matches });
  if (!mq.matches && sceneArgs && !destroyScenes) void bootScenes(sceneArgs.field, sceneArgs.fixedProgress);
});

let destroyScenes: (() => void) | null = null;
let stageBinding: StageBinding | null = null;

/** Scroll scenes: GSAP and ScrollTrigger load as their own chunk, after the page is usable. */
let sceneArgs: { field: ParticleField | null; fixedProgress: boolean } | null = null;

async function bootScenes(field: ParticleField | null, fixedProgress: boolean): Promise<void> {
  try {
    await bootScenesInner(field, fixedProgress);
  } finally {
    // Pin spacers (or their absence) are settled now: land on the URL fragment once.
    anchors.settle();
  }
}

async function bootScenesInner(field: ParticleField | null, fixedProgress: boolean): Promise<void> {
  sceneArgs = { field, fixedProgress };
  // Reduced motion registers no scene, so skip GSAP entirely: no ticker, no rAF loop.
  if (mq.matches || destroyScenes) return;
  try {
    const [{ registerScenes }, { gsap }, { ScrollTrigger }] = await Promise.all([
      import("./scenes/index.ts"),
      import("gsap"),
      import("gsap/ScrollTrigger"),
    ]);
    destroyScenes = registerScenes({
      gsap,
      ScrollTrigger,
      doc: document,
      win: window,
      field,
      fixedProgress,
      syncStage: stageBinding ? () => stageBinding?.sync() : undefined,
    });
  } catch {
    // Any failure leaves the static, fully visible page.
    root.classList.remove("scenes-on", "pin-on");
  }
}

/** Boot the particle field after first paint so the CTAs work immediately. */
function bootParticleField(): void {
  const stage = document.getElementById("stage");
  const query = new URLSearchParams(window.location.search);
  const fixed = query.has("p") || query.has("formation");
  // GSAP-free: hides the Stage after the narrative in every mode, reduced motion included.
  // Fixed-progress URLs (?p, ?formation) keep the Stage visible for screenshots.
  if (stage && !fixed && !stageBinding) stageBinding = bindStage({ doc: document, win: window, stage });
  if (!stage) {
    void bootScenes(null, false);
    return;
  }
  void import("./engine/particleField.ts")
    .then(async ({ createParticleField, progressFromQuery }) => {
      const fixedP = progressFromQuery(window.location.search);
      const debug = query.has("debug") || fixedP !== null;
      const field = await createParticleField({ stage, debug, initialProgress: fixedP ?? 0 });
      if (debug) (window as unknown as { __gitkinField?: unknown }).__gitkinField = field;
      stageBinding?.setField(field);
      await bootScenes(field, fixedP !== null);
    })
    .catch(() => {
      /* Static markup stays; the page is fully usable without the field. */
      void bootScenes(null, fixed);
    });
}

const idle = (window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number }).requestIdleCallback;
requestAnimationFrame(() => {
  if (idle) idle.call(window, bootParticleField, { timeout: 1200 });
  else setTimeout(bootParticleField, 120);
});

window.addEventListener("pagehide", () => {
  destroyScenes?.();
  stageBinding?.destroy();
  anchors.destroy();
  stageBinding = null;
  destroyCountUp();
});

