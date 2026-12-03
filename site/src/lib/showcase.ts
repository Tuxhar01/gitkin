/** Pure helpers for the Chapter 05 showcase sequence. */

/**
 * Maps sequence progress (0..1, after the screenshot has landed) to the active step index.
 * Steps own equal slices of the range; the last step holds until the end.
 */
export function stepIndex(progress: number, count: number): number {
  if (!Number.isFinite(progress) || count <= 1) return 0;
  const p = Math.min(1, Math.max(0, progress));
  return Math.min(count - 1, Math.floor(p * count));
}

/** Zero-padded step label such as "02 / 04". */
export function stepLabel(index: number, count: number): string {
  const pad = (n: number): string => String(n).padStart(2, "0");
  return `${pad(index + 1)} / ${pad(count)}`;
}

/**
 * Landing pose of the device as a function of landing progress (0..1):
 * tilt eases from `tilt` degrees to 0, scale from `from` to 1, opacity 0 to 1.
 */
export function landingPose(t: number, tilt = 15, from = 0.82): { rotateX: number; scale: number; opacity: number } {
  const c = Number.isFinite(t) ? Math.min(1, Math.max(0, t)) : 0;
  const e = 1 - Math.pow(1 - c, 3);
  return { rotateX: tilt * (1 - e), scale: from + (1 - from) * e, opacity: Math.min(1, c * 2.2) };
}
