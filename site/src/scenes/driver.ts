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

  const apply = (): void => {
    if (!stops.length) return;
    const m = mapScroll(c.win.scrollY, stops);
    if (stage) stage.dataset.progress = m.p.toFixed(4);
    if (!c.field || c.fixedProgress) return;
    c.field.setProgress(m.p);
    c.field.setDim(m.dim);
    c.field.setOrbit(m.orbit);
  };

  /**
   * Stage visibility is not decided here. The GSAP-free binder (stage.ts) recomputes it from the
   * scroll position on scroll, resize, load, hashchange and pageshow. The driver only asks for a
   * recompute after a ScrollTrigger refresh, when pin spacers have moved the section boxes.
   */
  const onRefresh = (): void => {
    measure();
    apply();
    c.syncStage?.();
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
  c.syncStage?.();
  return () => {
    c.ST.removeEventListener("refresh", onRefresh);
    trigger.kill();
  };
}
