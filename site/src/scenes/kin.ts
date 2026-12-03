import { frameScreenRect } from "../engine/viewLayout.ts";
import { KIN_TIMING, kinActiveStep, kinSchedule, landingPose, shotBox } from "../lib/showcase.ts";
import { pinVars, q, qa, type SceneCtx } from "./types.ts";

const SHOT_ASPECT = 1.6;
/** Border plus padding of .kin-shot on each side (px), kept in step with sections.css (1px + 6px). */
const CHROME = 7;
const GAP_TO_PARTICLES = 14;
/** Pin length in viewports: about 0.9 per step. */
export const KIN_PIN_VIEWPORTS = 3.5;
/** Class that turns the line masks on. It is set only while a line is away from its resting place. */
export const MOVING_CLASS = "is-moving";

/**
 * Chapter 05. Desktop: pinned. The product screenshot lands inside the particle frame (tilt, scale
 * and opacity scrubbed together), then the four steps change with masked caption lines. Each step
 * rests (lines at yPercent 0, no mask) for a stretch of scroll before the next change.
 * Narrow screens: no pin; each screenshot and caption reveals gently as it enters.
 */
export function kinScene(c: SceneCtx, cleanups: Array<() => void>): void {
  const sec = c.doc.getElementById("kin");
  const scene = sec && q(sec, ".kin-scene");
  const steps = scene && q(scene, ".kin-steps");
  if (!sec || !scene || !steps) return;
  const items = qa(steps, ".kin-step").map((li) => ({
    fig: q(li, ".kin-shot") as HTMLElement,
    h: q(li, ".kin-h") as HTMLElement,
    n: q(li, ".kin-n") as HTMLElement,
    lines: qa(li, ".kin-h .ln > span"),
    p: q(li, ".kin-p") as HTMLElement,
  }));
  if (items.length < 2 || items.some((i) => !i.fig || !i.h || !i.n || !i.p)) return;
  const { gsap } = c;

  /** Masks clip only while a line is moving; at rest the heading is never clipped. */
  const syncMask = (it: (typeof items)[number]): void => {
    const moving = it.lines.some((l) => Math.abs(Number(gsap.getProperty(l, "yPercent"))) > 0.05);
    it.h.classList.toggle(MOVING_CLASS, moving);
  };
  const syncMasks = (): void => items.forEach(syncMask);
  cleanups.push(() => items.forEach((it) => it.h.classList.remove(MOVING_CLASS)));

  if (!c.plan.pin) {
    for (const it of items) {
      gsap.from(it.fig, { opacity: 0, y: 28, ease: "none", scrollTrigger: { trigger: it.fig, start: "top 92%", end: "top 62%", scrub: 0.4 } });
      gsap.set(it.lines, { yPercent: 125 });
      gsap.to(it.lines, {
        yPercent: 0,
        ease: "none",
        stagger: 0.15,
        onUpdate: () => syncMask(it),
        onComplete: () => syncMask(it),
        onReverseComplete: () => syncMask(it),
        scrollTrigger: { trigger: it.n, start: "top 90%", end: "top 62%", scrub: 0.4 },
      });
      gsap.from(it.p, { opacity: 0, y: 14, ease: "none", scrollTrigger: { trigger: it.p, start: "top 94%", end: "top 70%", scrub: 0.4 } });
    }
    syncMasks();
    return;
  }

  const rail = qa(scene, ".kin-rail i");
  const figs = items.map((i) => i.fig);

  // Align the screenshot with the particle frame: the figure is the largest 16:10 image that fits
  // the rectangle the engine draws (outer box includes the bezel).
  const layout = (): void => {
    const w = c.doc.documentElement.clientWidth;
    const h = c.win.innerHeight;
    const frame = frameScreenRect(w, h);
    const d = shotBox(frame, SHOT_ASPECT, GAP_TO_PARTICLES, CHROME, { minX: w * 0.3, maxX: w - 8 });
    scene.style.setProperty("--dx", `${d.x.toFixed(1)}px`);
    scene.style.setProperty("--dw", `${d.w.toFixed(1)}px`);
    // The scene's top edge sits under the nav while pinned.
    scene.style.setProperty("--dt", `${(d.y - c.navHeight).toFixed(1)}px`);
  };
  layout();
  cleanups.push(() => ["--dx", "--dw", "--dt"].forEach((k) => scene.style.removeProperty(k)));

  // Hidden starting states.
  const pose0 = landingPose(0);
  gsap.set(figs, { transformPerspective: 1400, transformOrigin: "50% 55%", rotateX: pose0.rotateX, scale: pose0.scale, opacity: 0 });
  for (const it of items) {
    gsap.set(it.lines, { yPercent: 125 });
    gsap.set([it.n, it.p], { opacity: 0, y: 14 });
  }
  syncMasks();

  const { land, enter } = KIN_TIMING;
  const sched = kinSchedule(items.length);
  const tl = gsap.timeline({
    defaults: { ease: "none" },
    // The timeline's own update also runs while the scrub catches up after scrolling stops.
    onUpdate: () => {
      const idx = kinActiveStep(tl.time(), items.length);
      rail.forEach((r, k) => r.classList.toggle("is-on", k === idx));
      syncMasks();
    },
    scrollTrigger: {
      ...pinVars(c, scene, KIN_PIN_VIEWPORTS),
      scrub: 0.6,
      onRefresh: layout,
    },
  });

  // Landing: scale, tilt and opacity move together; the field dims behind it (see driver stops).
  tl.to(figs, { rotateX: 0, scale: 1, duration: land, ease: "power2.out" }, 0);
  tl.to(figs[0], { opacity: 1, duration: land * 0.55 }, 0);
  tl.to(items[0].lines, { yPercent: 0, duration: 0.7, ease: "power3.out", stagger: 0.12 }, land * 0.55);
  tl.to([items[0].n, items[0].p], { opacity: 1, y: 0, duration: 0.6, stagger: 0.1 }, land * 0.7);

  // Every change finishes within `enter` (1.5) of its start, so the rest window starts after it.
  for (let i = 1; i < items.length; i++) {
    const at = sched.changeAt[i];
    const prev = items[i - 1];
    const cur = items[i];
    tl.to(prev.lines, { yPercent: -125, duration: 0.45, ease: "power2.in", stagger: 0.06 }, at);
    tl.to([prev.n, prev.p], { opacity: 0, y: -10, duration: 0.4 }, at);
    // The next screenshot fades in over the current one, which is dropped once it is opaque.
    tl.to(cur.fig, { opacity: 1, duration: 0.7 }, at + 0.1);
    tl.set(prev.fig, { opacity: 0 }, at + 0.8);
    tl.to(cur.lines, { yPercent: 0, duration: 0.7, ease: "power3.out", stagger: 0.12 }, at + 0.6);
    tl.to([cur.n, cur.p], { opacity: 1, y: 0, duration: 0.6, stagger: 0.1 }, at + enter - 0.75);
  }
  tl.to({}, { duration: Math.max(0.01, sched.total - tl.duration()) });

  if (tl.scrollTrigger) c.pins.set("kin", tl.scrollTrigger);
}
