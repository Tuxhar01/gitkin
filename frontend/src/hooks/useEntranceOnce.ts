import { useEffect, useState } from "react";

/**
 * Longest entrance: the last stagger step (200ms) plus --dur-workspace (420ms), with headroom.
 * The CSS uses `backwards` fill, so dropping the flag after this point changes nothing visually.
 */
export const ENTRANCE_MS = 800;

/**
 * True for the first ENTRANCE_MS of one mount, then false for good. State (not a module flag)
 * keeps it per page load and per mounted App, and it can only ever go from true to false, so
 * a rerender, repo switch or conversation switch never replays the entrance.
 */
export function useEntranceOnce(durationMs: number = ENTRANCE_MS): boolean {
  const [entering, setEntering] = useState(true);
  useEffect(() => {
    const id = window.setTimeout(() => setEntering(false), durationMs);
    return () => window.clearTimeout(id);
  }, [durationMs]);
  return entering;
}
