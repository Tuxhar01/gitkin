/** Splits on whitespace; joining with single spaces gives the whitespace-normalised input. */
export function splitWords(text: string): string[] {
  return text.split(/\s+/u).filter((w) => w.length > 0);
}

/**
 * Opacity of word `index` of `total` at reveal progress 0..1. Non-decreasing in progress,
 * non-increasing in index, always within 0..1.
 */
export function wordOpacity(progress: number, index: number, total: number): number {
  if (!Number.isFinite(progress) || !Number.isFinite(index) || !Number.isFinite(total) || total <= 0) return 0;
  const p = Math.min(1, Math.max(0, progress));
  const lead = 3; // words fading in at once
  const pos = p * (total + lead) - Math.max(0, index);
  return Math.min(1, Math.max(0, pos / lead));
}
