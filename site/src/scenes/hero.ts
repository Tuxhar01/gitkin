import { q, qa, type SceneCtx } from "./types.ts";

/**
 * Hero scroll-out. The entrance is pure CSS (see scenes.css), so this only scrubs the
 * headline lines apart at different rates and fades the block to 0.15 as Chapter 01 arrives.
 * Transform and opacity only.
 */
export function heroScrollOut(c: SceneCtx): void {
  const hero = c.doc.getElementById("top");
  if (!hero) return;
  const lines = qa(hero, ".display .line");
  const wrap = q(hero, ".wrap");
  const scrollTrigger = {
    trigger: hero,
    start: `top top+=${c.navHeight}`,
    end: "bottom top+=120",
    scrub: true,
  };
  if (lines.length) {
    c.gsap.to(lines, {
      y: (i: number) => -(40 + i * 70),
      x: (i: number) => (i % 2 === 0 ? -1 : 1) * (14 + i * 10),
      ease: "none",
      scrollTrigger,
    });
  }
  if (wrap) c.gsap.to(wrap, { opacity: 0.15, ease: "power1.in", scrollTrigger });
}
