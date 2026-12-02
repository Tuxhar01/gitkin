import { useEffect, useState } from "react";

/** Same breakpoint as the layout CSS: below 900px the History_Panel is a drawer. */
export const NARROW_QUERY = "(max-width: 899px)";

function matches(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia(NARROW_QUERY).matches
    : false;
}

/** True below 900px. Falls back to false where matchMedia is unavailable (jsdom). */
export function useNarrowViewport(): boolean {
  const [narrow, setNarrow] = useState(matches);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mql = window.matchMedia(NARROW_QUERY);
    const update = () => setNarrow(mql.matches);
    update();
    mql.addEventListener?.("change", update);
    return () => mql.removeEventListener?.("change", update);
  }, []);
  return narrow;
}
