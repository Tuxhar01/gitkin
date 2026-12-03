import { FORMATION_ORDER, type FormationName } from "./formations.ts";

/** Smoothstep easing on [0, 1]. Monotonic, 0 at 0 and 1 at 1. */
export function ease(t: number): number {
  const c = clamp01(t);
  return c * c * (3 - 2 * c);
}

export function clamp01(v: number): number {
  return Number.isFinite(v) ? (v < 0 ? 0 : v > 1 ? 1 : v) : 0;
}

/**
 * Eased interpolation between two equal-length arrays. t is clamped to [0, 1].
 * Writes into `out` when given (same length), else allocates.
 */
export function morph(a: Float32Array, b: Float32Array, t: number, out?: Float32Array): Float32Array {
  const n = a.length;
  const dst = out && out.length === n ? out : new Float32Array(n);
  const e = ease(t);
  if (e <= 0) dst.set(a);
  else if (e >= 1) dst.set(b.length === n ? b : a);
  else for (let i = 0; i < n; i++) dst[i] = a[i] + (b[i] - a[i]) * e;
  return dst;
}

export interface FormationSample {
  /** Index of the segment, 0 .. FORMATION_ORDER.length - 2. */
  index: number;
  a: FormationName;
  b: FormationName;
  /** Linear position inside the segment, 0..1 (not eased). */
  t: number;
}

/** Maps global scroll progress 0..1 across the chapter keyframes to a pair and a local t. */
export function sampleFormations(progress: number, order: readonly FormationName[] = FORMATION_ORDER): FormationSample {
  const segments = order.length - 1;
  const p = clamp01(progress);
  const scaled = p * segments;
  const index = Math.min(segments - 1, Math.floor(scaled));
  return { index, a: order[index], b: order[index + 1], t: Math.min(1, scaled - index) };
}

/** Slow orbital sway amplitude (radians) and drift amount for each formation. */
export const FORMATION_MOTION: Record<FormationName, { orbit: number; drift: number }> = {
  constellation: { orbit: 0.42, drift: 1 },
  scatter: { orbit: 0.3, drift: 1.6 },
  waveform: { orbit: 0.07, drift: 0.5 },
  evidence: { orbit: 0.03, drift: 0.25 },
  frame: { orbit: 0, drift: 0.2 },
};

/** Ordinal position along the whole sequence, for monotonicity checks: index + t. */
export function sequencePosition(s: FormationSample): number {
  return s.index + s.t;
}
