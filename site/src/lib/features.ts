/**
 * Feature list: a disclosure list of real buttons (aria-expanded + aria-controls).
 * On wide screens one panel is open at a time and shows in a preview pane (layout is CSS);
 * on narrow screens it is an accordion where panels open independently. Without JS every
 * panel is open and visible.
 */

/** Next button index for a key press in a vertical list, or null when the key is not handled. */
export function nextFeatureIndex(current: number, key: string, count: number): number | null {
  if (count <= 0) return null;
  switch (key) {
    case "ArrowDown":
    case "ArrowRight":
      return (current + 1) % count;
    case "ArrowUp":
    case "ArrowLeft":
      return (current - 1 + count) % count;
    case "Home":
      return 0;
    case "End":
      return count - 1;
    default:
      return null;
  }
}

export function initFeatures(root: ParentNode, wideQuery: MediaQueryList): void {
  const list = root.querySelector<HTMLElement>("[data-features]");
  if (!list) return;
  const buttons = Array.from(list.querySelectorAll<HTMLButtonElement>("button[aria-controls]"));
  if (!buttons.length) return;
  const panelOf = (b: HTMLButtonElement): HTMLElement | null => document.getElementById(b.getAttribute("aria-controls") ?? "");
  const set = (b: HTMLButtonElement, open: boolean): void => {
    b.setAttribute("aria-expanded", String(open));
    const p = panelOf(b);
    if (p) p.hidden = !open;
    b.closest("li")?.classList.toggle("is-open", open);
  };
  const openOnly = (i: number): void => buttons.forEach((b, k) => set(b, k === i));

  openOnly(0);
  list.classList.add("is-ready");

  buttons.forEach((b, i) => {
    b.addEventListener("click", () => {
      if (wideQuery.matches) openOnly(i);
      else set(b, b.getAttribute("aria-expanded") !== "true");
    });
    b.addEventListener("keydown", (e) => {
      const n = nextFeatureIndex(i, e.key, buttons.length);
      if (n === null) return;
      e.preventDefault();
      buttons[n].focus();
      // On wide screens the preview follows keyboard focus; on narrow screens Enter and Space open it.
      if (wideQuery.matches) openOnly(n);
    });
    // Hover previews on wide screens as well, but nothing is only reachable by hover.
    b.closest("li")?.addEventListener("pointerenter", (e) => {
      if (wideQuery.matches && (e as PointerEvent).pointerType === "mouse") openOnly(i);
    });
  });
  wideQuery.addEventListener("change", () => {
    if (wideQuery.matches) {
      const open = buttons.findIndex((b) => b.getAttribute("aria-expanded") === "true");
      openOnly(open < 0 ? 0 : open);
    }
  });
}
