import { q, qa, type SceneCtx } from "./types.ts";

/**
 * Chapter titles: a masked word rise on enter (plays once) and a large outline numeral that
 * drifts at a different rate than the page. The hidden state is set here, in JS, on elements
 * that are below the fold; if this never runs, the titles are simply visible.
 */
export function chapterTitles(c: SceneCtx): void {
  const { gsap, ST } = c;
  for (const section of qa(c.doc, "main .chapter[data-chapter]")) {
    const head = q(section, ".chapter-head");
    if (!head) continue;
    const title = q(head, "h2[data-reveal]");
    const ghost = q(head, ".ghost-num");
    if (title) {
      const words = c.split(title, { mask: true });
      if (words.length) {
        gsap.set(words, { yPercent: 118 });
        let played = false;
        const play = (): void => {
          if (played) return;
          played = true;
          gsap.to(words, { yPercent: 0, duration: 1.05, ease: "power4.out", stagger: 0.09, overwrite: true });
          if (ghost) gsap.to(ghost, { opacity: 1, duration: 1.6, ease: "power2.out" });
        };
        if (ghost) gsap.set(ghost, { opacity: 0 });
        ST.create({ trigger: head, start: "top 88%", once: true, onEnter: play, onRefresh: (self) => self.progress > 0 && play() });
      }
    }
    if (ghost) {
      gsap.fromTo(
        ghost,
        { y: 36 },
        { y: -36, ease: "none", scrollTrigger: { trigger: section, start: "top bottom", end: "bottom top", scrub: true } },
      );
    }
  }
}
