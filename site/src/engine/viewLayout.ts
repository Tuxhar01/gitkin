// Shared placement of the particle group inside the viewport. The renderers and the
// Chapter 04 SVG overlay use the same numbers, so the overlay lines up with the particles.
import { evidenceSvgPoints, FRAME_HH, FRAME_HW } from "./formations.ts";

/** Vertical field of view (degrees) and camera distance used by both renderers. */
export const CAM_FOV_DEG = 40;
export const CAM_DISTANCE = 3.2;
const HALF_H = CAM_DISTANCE * Math.tan((CAM_FOV_DEG * Math.PI) / 360);

export interface GroupLayout {
  /** Scale of the formation cube, in world units. */
  sx: number;
  sy: number;
  sz: number;
  /** World-space x offset of the group centre. */
  ox: number;
}

/** Wide screens compose to the right (the headline stays clear); narrow screens centre. */
export function groupLayout(aspect: number): GroupLayout {
  const halfH = HALF_H;
  const halfW = halfH * aspect;
  if (aspect >= 1.15) {
    // At 16:9 and wider the centred 1280px text column reaches further right than the group's left
    // edge, so the Chapter 04 lanes would start under the evidence card. Ease the group right and
    // narrower from 16:10 (unchanged) to 16:9, which keeps the lanes clear of the card at 1536 to 1920.
    const k = Math.min(1, Math.max(0, (aspect - 1.6) / 0.18));
    return { sx: halfW * (0.58 - 0.05 * k), sy: halfH, sz: halfW * 0.5, ox: halfW * (0.37 + 0.035 * k) };
  }
  // Narrow and portrait screens (Phase 18): one uniform scale, so formations keep the desktop
  // proportion instead of stretching to a tall viewport. Centred, with a margin on every side.
  const sx = Math.min(halfW * NARROW_FILL, (halfH * NARROW_FILL) / NARROW_RATIO);
  return { sx, sy: sx * NARROW_RATIO, sz: sx * 0.82, ox: 0 };
}

/** sy / sx on narrow screens: the wide branch's proportion at 16:9 (about 1.06). */
export const NARROW_RATIO = 1.07;
/** Largest share of the half-extent the narrow formation may use. */
export const NARROW_FILL = 0.9;

export interface ScreenBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * Where the [-1, 1] formation square lands on screen (pixels) for the z = 0 plane.
 * `evidenceSvgPoints(box.w, box.h)` shifted by (box.x, box.y) gives node positions in viewport pixels.
 */
export function formationScreenBox(width: number, height: number): ScreenBox {
  const aspect = width / Math.max(1, height);
  const g = groupLayout(aspect);
  const halfW = HALF_H * aspect;
  // ndc = (scale * u + offset) / half-extent; screen = (ndc + 1) / 2 * size
  const ndcX = (u: number): number => (g.sx * u + g.ox) / halfW;
  const ndcY = (u: number): number => (g.sy * u) / HALF_H;
  const x0 = ((ndcX(-1) + 1) / 2) * width;
  const x1 = ((ndcX(1) + 1) / 2) * width;
  const yTop = ((1 - ndcY(1)) / 2) * height;
  const yBottom = ((1 - ndcY(-1)) / 2) * height;
  return { x: x0, y: yTop, w: x1 - x0, h: yBottom - yTop };
}

/** Evidence node positions in viewport pixels, aligned with the particle evidence formation. */
export function evidenceScreenPoints(width: number, height: number): { x: number; y: number; lane: number; index: number }[] {
  const box = formationScreenBox(width, height);
  return evidenceSvgPoints(box.w, box.h, 0).map((p) => ({ ...p, x: p.x + box.x, y: p.y + box.y }));
}

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Screen rectangle (pixels) of the particle "frame" outline, from its half extents in formation units. */
export function frameScreenRect(width: number, height: number): Rect {
  const box = formationScreenBox(width, height);
  const w = FRAME_HW * box.w;
  const h = FRAME_HH * box.h;
  return { x: box.x + box.w / 2 - w / 2, y: box.y + box.h / 2 - h / 2, w, h };
}

/** Largest box with the given aspect ratio that fits inside `rect` minus `pad` on every side, centred. */
export function fitAspect(rect: Rect, aspect: number, pad: number): Rect {
  const aw = Math.max(0, rect.w - pad * 2);
  const ah = Math.max(0, rect.h - pad * 2);
  const safe = aspect > 0 && Number.isFinite(aspect) ? aspect : 1.6;
  const w = Math.min(aw, ah * safe);
  const h = w / safe;
  return { x: rect.x + (rect.w - w) / 2, y: rect.y + (rect.h - h) / 2, w, h };
}
