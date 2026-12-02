/**
 * storage.ts
 *
 * Persistence of the active repository (localStorage) and the recent turns of
 * each repository (sessionStorage).
 *
 * Every storage access is wrapped in try/catch, so a browser that blocks or
 * throws on storage (private mode, quota, disabled) just runs without
 * persistence. Loaded data is shape-checked; anything corrupt is discarded.
 * Turns are stored per repo_id, capped at MAX_TURNS, and never hold audio.
 *
 * Requirements: 16.1 - 16.8
 */

import type { TimelineEntry } from "../api/client";

export const ACTIVE_REPO_KEY = "gitkin.activeRepo";
export const TURNS_KEY_PREFIX = "gitkin.turns.";
export const MAX_TURNS = 20;

/** One persisted turn: text and metadata only, no audio. */
export interface StoredTurn {
  turnId: string;
  repoId: string;
  question: string;
  answer: string;
  /** Full SHAs cited in the answer. */
  citations: string[];
  timeline: TimelineEntry[];
  /** Epoch milliseconds when the turn was stored. */
  at: number;
  /** Optional extras kept so a restored turn shows the same caveats. */
  status?: string;
  timelineNote?: string;
  unknowns?: string[];
}

// ---------------------------------------------------------------------------
// Guarded storage access
// ---------------------------------------------------------------------------

function read(area: "local" | "session", key: string): string | null {
  try {
    const store = area === "local" ? window.localStorage : window.sessionStorage;
    return store.getItem(key);
  } catch {
    return null;
  }
}

function write(area: "local" | "session", key: string, value: string | null): void {
  try {
    const store = area === "local" ? window.localStorage : window.sessionStorage;
    if (value === null) store.removeItem(key);
    else store.setItem(key, value);
  } catch {
    // Storage unavailable: continue without persistence.
  }
}

// ---------------------------------------------------------------------------
// Pure logic
// ---------------------------------------------------------------------------

/** The saved repo id if the listed repo ids contain it, otherwise null. */
export function resolveActiveRepo(
  saved: string | null | undefined,
  listedRepos: readonly string[],
): string | null {
  if (typeof saved !== "string" || saved === "") return null;
  return listedRepos.includes(saved) ? saved : null;
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((v) => typeof v === "string");
}

export function isStoredTurn(value: unknown, repoId: string): value is StoredTurn {
  if (typeof value !== "object" || value === null) return false;
  const t = value as Record<string, unknown>;
  return (
    typeof t.turnId === "string" &&
    t.repoId === repoId &&
    typeof t.question === "string" &&
    typeof t.answer === "string" &&
    isStringArray(t.citations) &&
    Array.isArray(t.timeline) &&
    t.timeline.every(
      (e) => typeof e === "object" && e !== null && typeof (e as TimelineEntry).sha === "string",
    ) &&
    typeof t.at === "number" &&
    (t.status === undefined || typeof t.status === "string") &&
    (t.timelineNote === undefined || typeof t.timelineNote === "string") &&
    (t.unknowns === undefined || isStringArray(t.unknowns))
  );
}

// ---------------------------------------------------------------------------
// Active repository (localStorage)
// ---------------------------------------------------------------------------

export function loadActiveRepo(): string | null {
  const value = read("local", ACTIVE_REPO_KEY);
  return typeof value === "string" && value !== "" ? value : null;
}

/** Save the active repo id; null (or empty) removes the saved value. */
export function saveActiveRepo(id: string | null): void {
  write("local", ACTIVE_REPO_KEY, id ? id : null);
}

// ---------------------------------------------------------------------------
// Turns (sessionStorage, per repo_id)
// ---------------------------------------------------------------------------

function turnsKey(repoId: string): string {
  return `${TURNS_KEY_PREFIX}${repoId}`;
}

/** Stored turns of one repository, oldest first. Corrupt data is removed and yields []. */
export function loadTurns(repoId: string): StoredTurn[] {
  if (!repoId) return [];
  const key = turnsKey(repoId);
  const raw = read("session", key);
  if (raw === null) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (Array.isArray(parsed) && parsed.every((t) => isStoredTurn(t, repoId))) {
      return (parsed as StoredTurn[]).slice(-MAX_TURNS);
    }
  } catch {
    // fall through to discard
  }
  write("session", key, null);
  return [];
}

/** Save the last MAX_TURNS turns of one repository. Turns of other repos are ignored. */
export function saveTurns(repoId: string, turns: readonly StoredTurn[]): void {
  if (!repoId) return;
  const own = turns.filter((t) => t.repoId === repoId).slice(-MAX_TURNS);
  try {
    write("session", turnsKey(repoId), JSON.stringify(own));
  } catch {
    // JSON.stringify failed: continue without persistence.
  }
}
