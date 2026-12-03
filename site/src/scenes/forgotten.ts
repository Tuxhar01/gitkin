import { pinVars, q, type SceneCtx } from "./types.ts";

/**
 * Chapter 02: the big statement. Each word scrubs from dim to pearl (keywords to lavender).
 * The words are split in place, so the sentence is still one readable sentence in the
 * accessibility tree. No blur: it was left out to keep the animation to opacity and colour.
 */
export function forgottenScene(c: SceneCtx): void {
  const sec = c.doc.getElementById("forgotten");
  const scene = sec && q(sec, ".scene");
  const statement = sec && q(sec, ".statement");
  if (!sec || !scene || !statement) return;
  const { gsap } = c;
  const words = c.split(statement);
  if (!words.length) return;
  const muted = c.token("--muted");
  const pearl = c.token("--pearl");
  const lavender = c.token("--lavender");

  gsap.set(words, { opacity: 0.55, color: muted });
  const scrollTrigger = c.plan.pin
    ? { ...pinVars(c, scene, 1.1), scrub: 0.5 }
    : { trigger: statement, start: "top 82%", end: "bottom 45%", scrub: 0.5 };
  const tl = gsap.timeline({ defaults: { ease: "none" }, scrollTrigger });
  tl.to(
    words,
    { opacity: 1, color: (_i: number, el: Element) => (el.closest(".kw") ? lavender : pearl), duration: 1.2, stagger: 0.45 },
    0,
  );
  if (c.plan.pin) {
    // Scene exit: the paragraph fades and lifts slightly as the pin releases.
    tl.to({}, { duration: 1.2 });
    tl.to(statement, { opacity: 0.08, y: -50, duration: 1.4 });
    if (tl.scrollTrigger) c.pins.set("forgotten", tl.scrollTrigger);
  }
}
