// Pure mapping from scroll position to particle progress, dim and orbit.
// Chapter i (0 = Chapter 01 ... 4 = Chapter 05) owns formation keyframe i of FORMATION_ORDER:
// 01 constellation, 02 scatter, 03 waveform, 04 evidence, 05 frame. The field holds a chapter's
// formation while that chapter is on screen and morphs to the next one in the last 0.8
// viewports of the chapter, so the new formation is complete when the next chapter's top
// reaches the top of the viewport.
import { FORMATION_ORDER } from "../engine/formations.ts";

export interface Stop {
  y: number;
  p: number;
  dim: number;
  orbit: number;
}

export interface ChapterBox {
  /** Document-space top and bottom of the chapter section (pin spacing included). */
  top: number;
  bottom: number;
  /** Scroll positions where the chapter's pin starts and ends, when it is pinned. */
  pinStart?: number;
  pinEnd?: number;
}

export interface StopInput {
  viewport: number;
  chapters: readonly ChapterBox[];
  /** Dim per chapter (0..1), same length as `chapters`. */
  dim: readonly number[];
  heroDim: number;
  /** Peak scroll-driven yaw in radians reached at the end of Chapter 01. */
  orbitPeak: number;
}

/** Progress value at which chapter `i` holds its formation. */
export function chapterProgress(i: number, chapterCount = FORMATION_ORDER.length): number {
  return Math.min(1, Math.max(0, i / Math.max(1, chapterCount - 1)));
}

/** Start of the morph out of a chapter, in viewports before the chapter's bottom. */
export const MORPH_WINDOW_VIEWPORTS = 0.8;

export function buildStops(input: StopInput): Stop[] {
  const { viewport: v, chapters } = input;
  const n = chapters.length;
  const stops: Stop[] = [];
  if (n === 0) return [{ y: 0, p: 0, dim: input.heroDim, orbit: 0 }];
  const first = chapters[0];
  stops.push({ y: 0, p: 0, dim: input.heroDim, orbit: 0 });
  stops.push({ y: Math.max(0, first.top - v), p: 0, dim: input.heroDim, orbit: 0 });
  for (let i = 0; i < n; i++) {
    const c = chapters[i];
    const p = chapterProgress(i, n);
    const last = i === n - 1;
    const holdEnd = last ? c.bottom : Math.max(c.top, c.bottom - MORPH_WINDOW_VIEWPORTS * v);
    let orbitStart = 0;
    let orbitEnd = 0;
    if (i === 0) {
      orbitEnd = input.orbitPeak;
    } else if (i === 1) {
      orbitStart = input.orbitPeak * 0.5;
      orbitEnd = input.orbitPeak * 0.5;
    }
    const peakAt = i === 0 ? Math.min(holdEnd, Math.max(c.top, c.pinEnd ?? holdEnd)) : holdEnd;
    stops.push({ y: c.top, p, dim: input.dim[i] ?? 0, orbit: orbitStart });
    if (i === 0 && peakAt > c.top) stops.push({ y: peakAt, p, dim: input.dim[i] ?? 0, orbit: orbitEnd });
    if (holdEnd > Math.max(c.top, i === 0 ? peakAt : c.top)) stops.push({ y: holdEnd, p, dim: input.dim[i] ?? 0, orbit: orbitEnd });
  }
  // Enforce non-decreasing y so the mapping is a function of scroll.
  for (let k = 1; k < stops.length; k++) if (stops[k].y < stops[k - 1].y) stops[k] = { ...stops[k], y: stops[k - 1].y };
  return stops;
}

export interface Mapped {
  p: number;
  dim: number;
  orbit: number;
}

/** Piecewise-linear lookup. Clamped outside the stop range; safe for zero-length segments. */
export function mapScroll(y: number, stops: readonly Stop[]): Mapped {
  if (stops.length === 0) return { p: 0, dim: 0, orbit: 0 };
  const s0 = stops[0];
  if (!Number.isFinite(y) || y <= s0.y) return { p: s0.p, dim: s0.dim, orbit: s0.orbit };
  const sN = stops[stops.length - 1];
  if (y >= sN.y) return { p: sN.p, dim: sN.dim, orbit: sN.orbit };
  let lo = 0;
  let hi = stops.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (stops[mid].y <= y) lo = mid;
    else hi = mid;
  }
  const a = stops[lo];
  const b = stops[hi];
  const span = b.y - a.y;
  if (span <= 0) return { p: b.p, dim: b.dim, orbit: b.orbit };
  const t = (y - a.y) / span;
  return { p: a.p + (b.p - a.p) * t, dim: a.dim + (b.dim - a.dim) * t, orbit: a.orbit + (b.orbit - a.orbit) * t };
}
