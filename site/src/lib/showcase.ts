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

/** Timeline units (not seconds) of the pinned Chapter 05 sequence. */
export const KIN_TIMING = {
  /** The device lands (scale, tilt, opacity). */
  land: 1.5,
  /** From the start of a step change until the next step is fully in. */
  enter: 1.5,
  /** Time a step then rests, fully readable, before the next change starts. */
  hold: 1.2,
  /** Time at which the first step is fully in. */
  firstRest: 2.0,
  /** Rest time kept after the last step. */
  tail: 1.5,
} as const;

export interface KinSchedule {
  total: number;
  /** Start of the change from step i-1 to step i (index 0 is unused: step 0 lands). */
  changeAt: number[];
  /** [start, end] of each step's rest window. */
  rest: Array<[number, number]>;
}

/** Where every step starts changing and where it rests. Rest windows never overlap a change. */
export function kinSchedule(count: number): KinSchedule {
  const { enter, hold, firstRest, tail } = KIN_TIMING;
  const n = Math.max(1, Math.floor(count));
  const rest: Array<[number, number]> = [[firstRest, firstRest + hold]];
  const changeAt: number[] = [0];
  for (let i = 1; i < n; i++) {
    const at = rest[i - 1][1];
    changeAt.push(at);
    rest.push([at + enter, at + enter + hold]);
  }
  const last = rest[n - 1];
  last[1] = last[0] + Math.max(hold, tail);
  return { total: last[1], changeAt, rest };
}

/** Active step for a timeline time: it switches half way through a change, so a rest window never straddles. */
export function kinActiveStep(time: number, count: number): number {
  if (!Number.isFinite(time)) return 0;
  const s = kinSchedule(count);
  let idx = 0;
  for (let i = 1; i < s.rest.length; i++) if (time >= s.changeAt[i] + KIN_TIMING.enter / 2) idx = i;
  return idx;
}

export interface ShotBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * Largest screenshot figure (outer box, including `chrome` px of border and padding on each side) that
 * keeps the image at `aspect` and sits inside `frame` minus `gap`, centred on the frame.
 * `minX` and `maxX` optionally bound the figure horizontally (very square windows).
 */
export function shotBox(
  frame: ShotBox,
  aspect: number,
  gap: number,
  chrome: number,
  bounds?: { minX?: number; maxX?: number },
): ShotBox {
  const a = aspect > 0 && Number.isFinite(aspect) ? aspect : 1.6;
  const left = Math.max(frame.x, bounds?.minX ?? -Infinity);
  const right = Math.min(frame.x + frame.w, bounds?.maxX ?? Infinity);
  const aw = Math.max(0, right - left - gap * 2);
  const ah = Math.max(0, frame.h - gap * 2);
  // outer h = (w - 2c) / a + 2c
  const w = Math.max(0, Math.min(aw, (ah - chrome * 2) * a + chrome * 2));
  const h = (w - chrome * 2) / a + chrome * 2;
  return { x: left + (right - left - w) / 2, y: frame.y + (frame.h - h) / 2, w, h };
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
