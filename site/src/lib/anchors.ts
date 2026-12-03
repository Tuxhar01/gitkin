// In-page navigation. Native scrolling only (window.scrollTo), no scroll hijacking.
// Pin spacers move section positions, so every landing position is measured from the live DOM.

const FALLBACK_HEADER = 64;

/** Height of the fixed header in px, measured. */
export function headerHeight(doc: Document): number {
  const h = doc.querySelector<HTMLElement>(".site-header")?.getBoundingClientRect().height ?? 0;
  return h > 0 ? h : FALLBACK_HEADER;
}

/** Publishes the measured header height as `--header-h` (used by scroll-margin-top). */
export function syncHeaderVar(doc: Document): number {
  const h = headerHeight(doc);
  doc.documentElement.style.setProperty("--header-h", `${Math.round(h * 100) / 100}px`);
  return h;
}

/**
 * Document y to scroll to so the target sits just under the header. A section whose scene is pinned
 * holds a pin spacer; the spacer's top is the pin start, and it does not move while the scene is pinned.
 */
export function landingTop(el: HTMLElement, win: Window, header: number): number {
  const spacer = el.querySelector<HTMLElement>(":scope > .pin-spacer");
  const box = (spacer ?? el).getBoundingClientRect();
  return Math.max(0, Math.round(box.top + win.scrollY - header));
}

/** The heading that names the section (its aria-labelledby target), else the target itself (e.g. the skip link's `main`). */
export function headingOf(el: HTMLElement): HTMLElement {
  const id = el.getAttribute("aria-labelledby");
  return (id ? el.ownerDocument.getElementById(id) : null) ?? el;
}

function focusHeading(el: HTMLElement): void {
  const h = headingOf(el);
  if (!h.hasAttribute("tabindex")) h.setAttribute("tabindex", "-1");
  h.focus({ preventScroll: true });
}

export interface Anchors {
  /** Re-resolve the current hash and jump there once, instantly. No-op once the visitor has scrolled. */
  settle(): void;
  destroy(): void;
}

export function wireAnchors(doc: Document, win: Window, reduced: () => boolean): Anchors {
  const loc = win.location;
  const history = win.history;
  // The browser scrolls to a fragment before pin spacers exist. With manual restoration it neither
  // restores a stale offset on reload nor second-guesses the correction below.
  if (loc.hash.length > 1 && "scrollRestoration" in history) history.scrollRestoration = "manual";

  const targetOf = (hash: string): HTMLElement | null => {
    if (hash.length < 2) return null;
    let id = hash.slice(1);
    try {
      id = decodeURIComponent(id);
    } catch {
      /* keep the raw id */
    }
    return doc.getElementById(id);
  };

  // CSS smooth scrolling would animate the browser's own fragment jump past our instant correction.
  const root = doc.documentElement;
  const hadHash = loc.hash.length > 1;
  if (hadHash) root.style.scrollBehavior = "auto";
  const restoreBehavior = (): void => {
    if (hadHash) root.style.removeProperty("scroll-behavior");
  };

  let userMoved = false;
  const moved = (): void => {
    userMoved = true;
    restoreBehavior();
  };
  const moveEvents = ["wheel", "touchstart", "keydown"] as const;
  moveEvents.forEach((t) => win.addEventListener(t, moved, { passive: true }));

  const goTo = (el: HTMLElement, behavior: ScrollBehavior): void => {
    win.scrollTo({ top: landingTop(el, win, headerHeight(doc)), behavior });
  };

  const onClick = (e: MouseEvent): void => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = (e.target as Element | null)?.closest?.<HTMLAnchorElement>('a[href^="#"]');
    if (!a || a.target || a.hasAttribute("download")) return;
    const hash = a.getAttribute("href") ?? "";
    const el = targetOf(hash);
    if (!el) return;
    e.preventDefault();
    userMoved = true;
    goTo(el, reduced() ? "instant" : "smooth");
    if (loc.hash !== hash) history.pushState(null, "", hash);
    focusHeading(el);
  };
  doc.addEventListener("click", onClick);

  // Back, forward and manual hash edits: resolve the target the same way, instantly.
  let raf = 0;
  const onHashNav = (): void => {
    if (raf) return;
    raf = win.requestAnimationFrame(() => {
      raf = 0;
      const el = targetOf(loc.hash);
      if (!el) return;
      userMoved = true;
      goTo(el, "instant");
      focusHeading(el);
    });
  };
  win.addEventListener("hashchange", onHashNav);
  win.addEventListener("popstate", onHashNav);

  let settled = false;
  const land = (): void => {
    const el = targetOf(loc.hash);
    if (el && !userMoved) goTo(el, "instant");
  };

  return {
    settle() {
      if (settled) return;
      settled = true;
      land();
      win.setTimeout(restoreBehavior, 1200);
      // Late layout (images, fonts, the load-time ScrollTrigger refresh) can still shift sections.
      if (doc.readyState !== "complete") win.addEventListener("load", () => win.requestAnimationFrame(land), { once: true });
    },
    destroy() {
      doc.removeEventListener("click", onClick);
      win.removeEventListener("hashchange", onHashNav);
      win.removeEventListener("popstate", onHashNav);
      moveEvents.forEach((t) => win.removeEventListener(t, moved));
      if (raf) win.cancelAnimationFrame(raf);
    },
  };
}
