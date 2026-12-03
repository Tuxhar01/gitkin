import { dimLevels } from "./plan.ts";
import { buildStops, mapScroll, type ChapterBox, type Stop } from "./progress.ts";
import type { SceneCtx } from "./types.ts";

export const CHAPTER_IDS = ["memory", "forgotten", "conversation", "evidence", "kin"] as const;

/**
 * One ScrollTrigger from the hero to the end of Chapter 05. Every scroll update maps the scroll
 * position to particle progress (keyframes 0, .25, .5, .75, 1), dim and orbit. The field
 * smooths the value itself, so the morph follows the scrollbar without a hand-rolled easing here.
 */
export function progressDriver(c: SceneCtx): () => void {
  const sections = CHAPTER_IDS.map((id) => c.doc.getElementById(id));
  const hero = c.doc.getElementById("top");
  const stage = c.doc.getElementById("stage");
  if (!hero || sections.some((s) => !s)) return () => undefined;
  const wide = c.plan.pin;
  const levels = dimLevels(wide);
  const orbitPeak = wide ? 1.1 : 0.8;
  let stops: Stop[] = [];

  const measure = (): void => {
    const y = c.win.scrollY;
    const chapters: ChapterBox[] = sections.map((s, i) => {
      const r = (s as HTMLElement).getBoundingClientRect();
      const pin = c.pins.get(CHAPTER_IDS[i]);
      return { top: r.top + y, bottom: r.bottom + y, pinStart: pin?.start, pinEnd: pin?.end };
    });
    stops = buildStops({ viewport: c.win.innerHeight, chapters, dim: levels.chapters, heroDim: levels.hero, orbitPeak });
  };

  const lastSection = sections[sections.length - 1] as HTMLElement;
  /** Fade the fixed field out once Chapter 05 scrolls away, so it never sits under later sections. */
  const fadeAfterScenes = (): void => {
    if (!stage || c.fixedProgress) return;
    const vh = c.win.innerHeight;
    const o = Math.min(1, Math.max(0, (lastSection.getBoundingClientRect().bottom - vh * 0.3) / (vh * 0.6)));
    stage.style.opacity = o >= 1 ? "" : o.toFixed(3);
  };

  const apply = (): void => {
    fadeAfterScenes();
    if (!stops.length) return;
    const m = mapScroll(c.win.scrollY, stops);
    if (stage) stage.dataset.progress = m.p.toFixed(4);
    if (!c.field || c.fixedProgress) return;
    c.field.setProgress(m.p);
    c.field.setDim(m.dim);
    c.field.setOrbit(m.orbit);
  };

  const onRefresh = (): void => {
    measure();
    apply();
  };
  c.ST.addEventListener("refresh", onRefresh);
  const trigger = c.ST.create({
    trigger: hero,
    start: "top top",
    endTrigger: sections[sections.length - 1] as HTMLElement,
    end: "bottom bottom",
    onUpdate: apply,
    onToggle: apply,
  });
  measure();
  apply();
  return () => {
    c.ST.removeEventListener("refresh", onRefresh);
    trigger.kill();
  };
}
