// Particle Stage visibility. Pure function plus a small DOM binder. Nothing here imports GSAP,
// so the same code serves the scene path and the reduced-motion path.

export interface StageBoxes {
  /** Current scroll position in px. */
  scrollY: number;
  /** Viewport height in px. */
  viewport: number;
  /** Document y where the narrative (Chapter 05) ends. */
  narrativeEnd: number;
  /** Document y where the first post-narrative section (How It Works) starts. */
  postStart: number;
}

export interface StageVisibility {
  /** 0..1. */
  opacity: number;
  /** False whenever opacity is 0: the render loop can pause. */
  active: boolean;
}

/** How It Works counts as readable once its top passes this fraction of the viewport height. */
export const READABLE_AT = 0.75;
/** The fade lasts at most this fraction of the viewport height. */
export const FADE_BAND = 0.25;

const finite = (n: number, fallback: number): number => (Number.isFinite(n) ? n : fallback);

/**
 * Opacity is 1 inside the narrative and fades over a short band as Chapter 05 ends. It reaches 0
 * when the How It Works top has risen to 75% of the viewport (before its content is readable)
 * and stays 0 for every later scroll position.
 */
export function stageVisibility(b: StageBoxes): StageVisibility {
  const vh = Math.max(1, finite(b.viewport, 1));
  const y = finite(b.scrollY, 0);
  const narrativeEnd = finite(b.narrativeEnd, Infinity);
  const postStart = finite(b.postStart, narrativeEnd);
  const fadeEnd = postStart - vh * READABLE_AT;
  // No usable boxes: there is no narrative end to measure against, so the stage stays visible.
  if (!Number.isFinite(fadeEnd)) return { opacity: 1, active: true };
  // The fade begins when Chapter 05's pin ends (its bottom meets the viewport bottom) and lasts
  // at most FADE_BAND of a viewport, so it always finishes at fadeEnd.
  const band = Math.max(1, Math.min(fadeEnd - (narrativeEnd - vh), vh * FADE_BAND));
  const start = fadeEnd - band;
  const raw = y <= start ? 1 : y >= fadeEnd ? 0 : 1 - (y - start) / band;
  const opacity = Math.min(1, Math.max(0, raw));
  return { opacity, active: opacity > 0 };
}

/** The parts of the particle field the binder drives. */
export interface StageField {
  setActive?(active: boolean): void;
}

export interface StageBinding {
  /** Recompute from the current scroll position and apply. */
  sync(): void;
  /** Attach (or replace) the field once it exists; re-applies the current state. */
  setField(field: StageField | null): void;
  destroy(): void;
}

export interface BindStageOptions {
  doc: Document;
  win: Window;
  stage: HTMLElement;
  narrativeEndId?: string;
  postStartId?: string;
}

/** Use the pin spacer when GSAP wrapped the section: its box is stable while the section is pinned. */
function stableBox(el: HTMLElement): HTMLElement {
  const parent = el.parentElement;
  return parent && parent.classList.contains("pin-spacer") ? parent : el;
}

/**
 * Keeps `#stage` in step with the scroll position. Listens to scroll (passive, rAF-throttled),
 * resize, load, hashchange and pageshow, and syncs once straight away. ScrollTrigger refresh calls
 * `sync()` from the driver. Boxes are measured on every sync, so no state can go stale.
 */
export function bindStage(o: BindStageOptions): StageBinding {
  const { doc, win, stage } = o;
  const endEl = doc.getElementById(o.narrativeEndId ?? "kin");
  const postEl = doc.getElementById(o.postStartId ?? "how");
  let field: StageField | null = null;
  let raf = 0;
  let destroyed = false;
  let lastActive: boolean | null = null;

  const measure = (): StageBoxes => {
    const y = win.scrollY;
    const end = endEl ? stableBox(endEl).getBoundingClientRect().bottom + y : Infinity;
    const post = postEl ? stableBox(postEl).getBoundingClientRect().top + y : end;
    return { scrollY: y, viewport: win.innerHeight, narrativeEnd: end, postStart: post };
  };

  const sync = (): void => {
    if (destroyed) return;
    // Without both anchors there is no narrative to leave: leave the stage as the page made it.
    if (!endEl) return;
    const v = stageVisibility(measure());
    stage.style.opacity = v.opacity >= 1 ? "" : v.opacity.toFixed(3);
    stage.style.visibility = v.active ? "" : "hidden";
    stage.dataset.active = String(v.active);
    if (lastActive !== v.active) {
      lastActive = v.active;
      field?.setActive?.(v.active);
    }
  };

  const onScroll = (): void => {
    if (raf || destroyed) return;
    raf = win.requestAnimationFrame(() => {
      raf = 0;
      sync();
    });
  };
  const direct = (): void => sync();

  win.addEventListener("scroll", onScroll, { passive: true });
  win.addEventListener("resize", direct);
  win.addEventListener("load", direct);
  win.addEventListener("hashchange", direct);
  win.addEventListener("pageshow", direct);
  sync();

  return {
    sync,
    setField(f) {
      field = f;
      // Tell the new field its state even if it matches what the stage already shows.
      if (f && lastActive !== null) f.setActive?.(lastActive);
      sync();
    },
    destroy() {
      destroyed = true;
      if (raf) win.cancelAnimationFrame(raf);
      raf = 0;
      win.removeEventListener("scroll", onScroll);
      win.removeEventListener("resize", direct);
      win.removeEventListener("load", direct);
      win.removeEventListener("hashchange", direct);
      win.removeEventListener("pageshow", direct);
    },
  };
}
