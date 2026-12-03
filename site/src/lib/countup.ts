/** Count-up helpers. The DOM always holds the final value; the animation only enhances it. */

/** Eased value at progress t. Exactly `target` once t >= 1, and never above it. */
export function countAt(target: number, t: number): number {
  if (!Number.isFinite(target)) return 0;
  if (!Number.isFinite(t) || t <= 0) return 0;
  if (t >= 1) return target;
  const e = 1 - Math.pow(1 - t, 3);
  return Math.min(target, Math.floor(target * e));
}

/** Text shown for a count, with an optional fixed suffix such as "/22". */
export function formatCount(value: number, suffix = ""): string {
  return `${Math.max(0, Math.round(value))}${suffix}`;
}

/** Final text for an element: its data-count plus optional data-suffix. */
export function finalText(el: HTMLElement): string {
  return formatCount(Number(el.dataset.count ?? "0"), el.dataset.suffix ?? "");
}

/**
 * Progressive enhancement. The markup already holds the final numbers. When motion is allowed and
 * an element enters view, it counts up once, then settles on the exact final text. The observer
 * is disconnected after use. Returns a cleanup function.
 */
export function initCountUp(
  root: ParentNode,
  opts: { reduced: boolean; durationMs?: number; win?: Window & typeof globalThis },
): () => void {
  const win = opts.win ?? (window as Window & typeof globalThis);
  const els = Array.from(root.querySelectorAll<HTMLElement>("[data-count]"));
  if (opts.reduced || !els.length || typeof win.IntersectionObserver === "undefined") return () => {};
  const duration = opts.durationMs ?? 1100;
  const rafs = new Set<number>();
  const run = (el: HTMLElement): void => {
    const target = Number(el.dataset.count);
    if (!Number.isFinite(target)) return;
    const start = win.performance.now();
    const tick = (now: number): void => {
      const t = (now - start) / duration;
      if (t >= 1) {
        el.textContent = finalText(el);
        return;
      }
      el.textContent = formatCount(countAt(target, t), el.dataset.suffix ?? "");
      rafs.add(win.requestAnimationFrame(tick));
    };
    el.textContent = formatCount(0, el.dataset.suffix ?? "");
    rafs.add(win.requestAnimationFrame(tick));
  };
  const io = new win.IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      io.unobserve(e.target);
      run(e.target as HTMLElement);
    }
  }, { threshold: 0.6 });
  els.forEach((el) => io.observe(el));
  return () => {
    io.disconnect();
    rafs.forEach((id) => win.cancelAnimationFrame(id));
    rafs.clear();
    els.forEach((el) => {
      el.textContent = finalText(el);
    });
  };
}

