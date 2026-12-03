import { q, qa, type SceneCtx } from "./types.ts";

/**
 * How it works: a progress line is drawn (stroke-dashoffset) as the steps scroll through, and each
 * step's numeral and dot light up when the line reaches them. Only decorative parts change state;
 * the step text is always fully visible.
 */
export function howScene(c: SceneCtx): void {
  const sec = c.doc.getElementById("how");
  const wrap = sec && q(sec, ".rail-wrap");
  if (!sec || !wrap) return;
  const fills = qa<SVGLineElement>(wrap, ".rail-fill");
  const nums = qa(wrap, ".step-num");
  const dots = qa(wrap, ".step-dot");
  if (!fills.length || !nums.length) return;
  const { gsap } = c;
  const last = nums.length - 1;

  gsap.set(fills, { strokeDashoffset: 100 });
  nums.forEach((n) => n.classList.remove("is-on"));
  dots.forEach((d) => d.classList.remove("is-on"));
  const mark = (i: number, on: boolean): void => {
    nums[i]?.classList.toggle("is-on", on);
    dots[i]?.classList.toggle("is-on", on);
  };
  const tl = gsap.timeline({
    defaults: { ease: "none" },
    scrollTrigger: {
      trigger: wrap,
      start: c.plan.pin ? "top 78%" : "top 72%",
      end: c.plan.pin ? "bottom 62%" : "bottom 58%",
      scrub: 0.4,
    },
  });
  tl.to(fills, { strokeDashoffset: 0, duration: last }, 0);
  // Numerals and dots light up from the line's progress, in both scroll directions.
  const st = tl.scrollTrigger;
  const sync = (): void => {
    const lit = (st?.progress ?? 0) * last;
    nums.forEach((_n, i) => mark(i, lit >= i - 0.0001 && (st?.progress ?? 0) > 0));
  };
  if (st) {
    st.vars.onUpdate = sync;
    st.vars.onRefresh = sync;
  }
}
