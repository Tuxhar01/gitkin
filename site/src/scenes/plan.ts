export interface SceneEnv {
  /** prefers-reduced-motion: reduce */
  reduced: boolean;
  /** Viewport wide enough for pinned scenes. */
  wide: boolean;
}

export interface ScenePlan {
  /** False means nothing is registered: no triggers, no pins, no hidden states. */
  register: boolean;
  /** Pin Chapters 01, 02 and 04 (desktop only). */
  pin: boolean;
  /** Draw the Chapter 04 SVG overlay over the particle formation (needs the pinned layout). */
  overlay: boolean;
}

export const WIDE_QUERY = "(min-width: 901px)";

/** Reduced motion registers no scrubbed or pinned animation. Narrow screens use unpinned scrubbed reveals. */
export function planScenes(env: SceneEnv): ScenePlan {
  if (env.reduced) return { register: false, pin: false, overlay: false };
  return { register: true, pin: env.wide, overlay: env.wide };
}

/** Dim per chapter 01..05 (0 clear, 1 almost off) and the hero, tuned for text over the field. */
export function dimLevels(wide: boolean): { hero: number; chapters: number[] } {
  return wide
    ? { hero: 0, chapters: [0.3, 0.7, 0.3, 0.2, 0.15] }
    : { hero: 0.15, chapters: [0.3, 0.5, 0.35, 0.75, 0.3] };
}
