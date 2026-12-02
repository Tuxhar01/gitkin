import { useCallback, useEffect, useState } from "react";

const EDGE_PX = 2;

/**
 * Sets data-fade-top / data-fade-bottom on a scroll container, true only while content
 * overflows in that direction. Pair with the `gk-fade-y` class (a CSS mask).
 *
 * Returns a callback ref, so it also works for a container that mounts later (the history
 * panel list). One passive scroll listener, throttled with requestAnimationFrame. Size and
 * content changes are picked up by a ResizeObserver and a MutationObserver when the browser
 * has them. Everything is removed on unmount or when the element changes.
 */
export function useScrollEdges(): (el: HTMLElement | null) => void {
  const [el, setEl] = useState<HTMLElement | null>(null);

  useEffect(() => {
    if (el === null) return;
    let frame = 0;

    const measure = () => {
      frame = 0;
      const { scrollTop, scrollHeight, clientHeight } = el;
      const overflow = scrollHeight - clientHeight > EDGE_PX;
      const top = overflow && scrollTop > EDGE_PX;
      const bottom = overflow && scrollTop + clientHeight < scrollHeight - EDGE_PX;
      el.setAttribute("data-fade-top", String(top));
      el.setAttribute("data-fade-bottom", String(bottom));
    };
    const schedule = () => {
      if (frame === 0) frame = window.requestAnimationFrame(measure);
    };

    measure();
    el.addEventListener("scroll", schedule, { passive: true });
    const resize = typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
    resize?.observe(el);
    const mutation = typeof MutationObserver !== "undefined" ? new MutationObserver(schedule) : null;
    mutation?.observe(el, { childList: true, subtree: true });

    return () => {
      el.removeEventListener("scroll", schedule);
      resize?.disconnect();
      mutation?.disconnect();
      if (frame !== 0) window.cancelAnimationFrame(frame);
      el.removeAttribute("data-fade-top");
      el.removeAttribute("data-fade-bottom");
    };
  }, [el]);

  return useCallback((node: HTMLElement | null) => setEl(node), []);
}
