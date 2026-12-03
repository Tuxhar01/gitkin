import { fitAspect, frameScreenRect } from "../engine/viewLayout.ts";
import { landingPose, stepIndex } from "../lib/showcase.ts";
import { pinVars, q, qa, type SceneCtx } from "./types.ts";

const SHOT_ASPECT = 1.6;
/** Bezel padding of .kin-shot (px), kept in step with sections.css. */
const BEZEL = 6;
const GAP_TO_PARTICLES = 14;
/** Pin length in viewports. */
export const KIN_PIN_VIEWPORTS = 3;

/**
 * Chapter 05. Desktop: pinned. The product screenshot lands inside the particle frame (tilt, scale
 * and opacity scrubbed together), then the four steps crossfade with masked caption lines.
 * Narrow screens: no pin; each screenshot and caption reveals gently as it enters.
 */
export function kinScene(c: SceneCtx, cleanups: Array<() => void>): void {
  const sec = c.doc.getElementById("kin");
  const scene = sec && q(sec, ".kin-scene");
  const steps = scene && q(scene, ".kin-steps");
  if (!sec || !scene || !steps) return;
  const items = qa(steps, ".kin-step").map((li) => ({
    fig: q(li, ".kin-shot") as HTMLElement,
    n: q(li, ".kin-n") as HTMLElement,
    lines: qa(li, ".kin-h .ln > span"),
    p: q(li, ".kin-p") as HTMLElement,
  }));
  if (items.length < 2 || items.some((i) => !i.fig || !i.n || !i.p)) return;
  const { gsap } = c;

  if (!c.plan.pin) {
    for (const it of items) {
      gsap.from(it.fig, { opacity: 0, y: 28, ease: "none", scrollTrigger: { trigger: it.fig, start: "top 92%", end: "top 62%", scrub: 0.4 } });
      gsap.set(it.lines, { yPercent: 110 });
      gsap.to(it.lines, { yPercent: 0, ease: "none", stagger: 0.15, scrollTrigger: { trigger: it.n, start: "top 90%", end: "top 62%", scrub: 0.4 } });
      gsap.from(it.p, { opacity: 0, y: 14, ease: "none", scrollTrigger: { trigger: it.p, start: "top 94%", end: "top 70%", scrub: 0.4 } });
    }
    return;
  }

  const rail = qa(scene, ".kin-rail i");
  const figs = items.map((i) => i.fig);

  // Align the screenshot with the particle frame: same rectangle the engine draws.
  const layout = (): void => {
    const w = c.doc.documentElement.clientWidth;
    const h = c.win.innerHeight;
    const frame = frameScreenRect(w, h);
    const d = fitAspect(frame, SHOT_ASPECT, GAP_TO_PARTICLES);
    const figH = (d.w - BEZEL * 2) / SHOT_ASPECT + BEZEL * 2;
    const centreY = d.y + d.h / 2;
    scene.style.setProperty("--dx", `${d.x.toFixed(1)}px`);
    scene.style.setProperty("--dw", `${d.w.toFixed(1)}px`);
    // The scene's top edge sits under the nav while pinned.
    scene.style.setProperty("--dt", `${(centreY - figH / 2 - c.navHeight).toFixed(1)}px`);
  };
  layout();
  cleanups.push(() => ["--dx", "--dw", "--dt"].forEach((k) => scene.style.removeProperty(k)));

  // Hidden starting states.
  const pose0 = landingPose(0);
  gsap.set(figs, { transformPerspective: 1400, transformOrigin: "50% 55%", rotateX: pose0.rotateX, scale: pose0.scale, opacity: 0 });
  for (const it of items) {
    gsap.set(it.lines, { yPercent: 110 });
    gsap.set([it.n, it.p], { opacity: 0, y: 14 });
  }

  const LAND = 1.7;
  const STEP = 2.0;
  const T1 = LAND + 0.9;
  const total = T1 + STEP * (items.length - 1) + 1.0;
  const tl = gsap.timeline({
    defaults: { ease: "none" },
    scrollTrigger: {
      ...pinVars(c, scene, KIN_PIN_VIEWPORTS),
      scrub: 0.6,
      onRefresh: layout,
      onUpdate: () => {
        const start = T1 - STEP;
        const idx = stepIndex((tl.time() - start) / (STEP * items.length), items.length);
        rail.forEach((r, k) => r.classList.toggle("is-on", k === idx));
      },
    },
  });

  // Landing: scale, tilt and opacity move together; the field dims behind it (see driver stops).
  tl.to(figs, { rotateX: 0, scale: 1, duration: LAND, ease: "power2.out" }, 0);
  tl.to(figs[0], { opacity: 1, duration: LAND * 0.55 }, 0);
  tl.to(items[0].lines, { yPercent: 0, duration: 0.8, ease: "power3.out", stagger: 0.12 }, LAND * 0.55);
  tl.to([items[0].n, items[0].p], { opacity: 1, y: 0, duration: 0.7, stagger: 0.1 }, LAND * 0.7);

  for (let i = 1; i < items.length; i++) {
    const at = T1 + STEP * (i - 1);
    const prev = items[i - 1];
    const cur = items[i];
    // The next screenshot fades in over the current one, which is dropped once it is opaque.
    tl.to(prev.lines, { yPercent: -110, duration: 0.5, ease: "power2.in", stagger: 0.06 }, at);
    tl.to([prev.n, prev.p], { opacity: 0, y: -10, duration: 0.4 }, at);
    tl.to(cur.fig, { opacity: 1, duration: 0.7 }, at + 0.1);
    tl.set(prev.fig, { opacity: 0 }, at + 0.8);
    tl.to(cur.lines, { yPercent: 0, duration: 0.8, ease: "power3.out", stagger: 0.12 }, at + 0.55);
    tl.to([cur.n, cur.p], { opacity: 1, y: 0, duration: 0.6, stagger: 0.1 }, at + 0.7);
  }
  tl.to({}, { duration: Math.max(0.01, total - tl.duration()) });

  if (tl.scrollTrigger) c.pins.set("kin", tl.scrollTrigger);
}
