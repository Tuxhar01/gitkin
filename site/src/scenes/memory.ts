import { pinVars, q, qa, type SceneCtx } from "./types.ts";

/** Chapter 01: pinned on desktop. Three captions play in sequence while the field orbits (see driver). */
export function memoryScene(c: SceneCtx): void {
  const sec = c.doc.getElementById("memory");
  const scene = sec && q(sec, ".scene");
  if (!sec || !scene) return;
  const caps = qa(scene, ".captions li");
  if (!caps.length) return;
  const { gsap } = c;

  if (!c.plan.pin) {
    // Narrow screens: no pin, the captions stay a readable list and ease in once.
    gsap.from(caps, {
      opacity: 0,
      y: 18,
      stagger: 0.15,
      ease: "none",
      scrollTrigger: { trigger: caps[0], start: "top 88%", end: "top 55%", scrub: true },
    });
    return;
  }

  gsap.set(caps, { opacity: 0, y: 26 });
  gsap.set(caps[0], { opacity: 1, y: 0 }); // the first caption is there when the pin starts
  const tl = gsap.timeline({
    defaults: { ease: "none" },
    scrollTrigger: { ...pinVars(c, scene, 0.8), scrub: 0.6 },
  });
  caps.forEach((cap, i) => {
    const at = i * 2.2;
    if (i > 0) tl.to(cap, { opacity: 1, y: 0, duration: 0.7 }, at);
    if (i < caps.length - 1) tl.to(cap, { opacity: 0, y: -26, duration: 0.7 }, at + 1.5);
  });
  tl.to({}, { duration: 0.8 }); // hold the last caption
  if (tl.scrollTrigger) c.pins.set("memory", tl.scrollTrigger);
}
