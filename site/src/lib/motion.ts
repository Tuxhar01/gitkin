export interface MotionPlan {
  scrub: boolean;
  drift: boolean;
  pointerField: boolean;
  words: "animated" | "static";
}

/** Reduced motion turns off every scrubbed or ambient effect. */
export function planMotion(reduced: boolean): MotionPlan {
  return reduced
    ? { scrub: false, drift: false, pointerField: false, words: "static" }
    : { scrub: true, drift: true, pointerField: true, words: "animated" };
}
