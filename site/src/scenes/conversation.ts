import { q, type SceneCtx } from "./types.ts";

/** Chapter 03: the sample question types in word by word, linked to scroll rather than a timer. */
export function conversationScene(c: SceneCtx): void {
  const sec = c.doc.getElementById("conversation");
  const ask = sec && q(sec, ".ask");
  if (!sec || !ask) return;
  const words = c.split(ask);
  if (!words.length) return;
  const { gsap } = c;
  gsap.set(words, { opacity: 0, y: 14 });
  gsap.to(words, {
    opacity: 1,
    y: 0,
    ease: "none",
    stagger: 0.35,
    duration: 0.5,
    scrollTrigger: { trigger: ask, start: "top 88%", end: "top 48%", scrub: 0.4 },
  });
}
