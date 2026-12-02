/**
 * history.ts: the History_Store.
 *
 * Repository-scoped conversation history in one versioned localStorage key.
 * Pure functions over a small guarded storage wrapper; no framework imports.
 *
 * - Keyed by repoId only. Display names never matter.
 * - At most MAX_CONVERSATIONS per repo (least recently updated evicted) and
 *   MAX_TURNS_PER_CONVERSATION per conversation (oldest dropped).
 * - Loaded data is shape-checked per conversation; bad records are discarded.
 * - A failed write evicts the least recently updated conversation across all
 *   repos and retries once. A second failure is returned as a typed result.
 *   Nothing here throws to callers.
 * - Only StoredTurn-shaped data is accepted, and only known StoredTurn fields
 *   are kept, so credentials and audio have no way in.
 *
 * Requirements: 78.1 - 78.9, 78.25, 78.28
 */

import { isStoredTurn, loadTurns, type StoredTurn } from "./storage";

export const HISTORY_KEY = "gitkin.history.v1";
export const MAX_CONVERSATIONS = 30;
export const MAX_TURNS_PER_CONVERSATION = 50;
export const TITLE_MAX_CHARS = 60;
export const DEFAULT_TITLE = "New conversation";
const RENAME_MAX_CHARS = 120;

export interface Conversation {
  id: string;
  repoId: string;
  title: string;
  /** Epoch ms. */
  createdAt: number;
  /** Epoch ms, bumped on every appendTurn and rename. */
  updatedAt: number;
  turns: StoredTurn[];
  /** Commit count at last save, if known. */
  repoRevision?: number;
}

export interface RepoHistory {
  conversations: Conversation[];
  activeConversationId: string | null;
  migrated: boolean;
}

export interface HistoryIndex {
  version: 1;
  repos: Record<string, RepoHistory>;
}

export type HistoryFailure = "quota" | "unavailable" | "invalid" | "not_found";

/** Result of a mutation. `value` is the in-memory result even when saving failed. */
export interface HistoryResult<T> {
  ok: boolean;
  reason?: HistoryFailure;
  value: T | null;
}

// ---------------------------------------------------------------------------
// Guarded storage
// ---------------------------------------------------------------------------

function readRaw(): string | null {
  try {
    return window.localStorage.getItem(HISTORY_KEY);
  } catch {
    return null;
  }
}

function removeRaw(): void {
  try {
    window.localStorage.removeItem(HISTORY_KEY);
  } catch {
    // ignore
  }
}

function classify(err: unknown): HistoryFailure {
  const e = err as { name?: string; code?: number } | null;
  if (e && (e.name === "QuotaExceededError" || e.name === "NS_ERROR_DOM_QUOTA_REACHED" || e.code === 22 || e.code === 1014)) {
    return "quota";
  }
  return "unavailable";
}

// ---------------------------------------------------------------------------
// Time and ids
// ---------------------------------------------------------------------------

let lastStamp = 0;
/** Epoch ms that never repeats or goes backwards within this module, so recency order is stable. */
function stamp(): number {
  lastStamp = Math.max(Date.now(), lastStamp + 1);
  return lastStamp;
}

export function newId(): string {
  try {
    const c = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto;
    if (c && typeof c.randomUUID === "function") return c.randomUUID();
  } catch {
    // fall through
  }
  const part = () => Math.random().toString(16).slice(2, 10).padEnd(8, "0");
  return `${part()}-${part()}-${part()}-${Date.now().toString(16)}`;
}

// ---------------------------------------------------------------------------
// Titles
// ---------------------------------------------------------------------------

/** Title from the first user question. Deterministic, local, no LLM. */
export function generateTitle(firstUserQuestion?: string | null): string {
  if (typeof firstUserQuestion !== "string") return DEFAULT_TITLE;
  const collapsed = firstUserQuestion
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^[\s\p{P}\p{S}]+/u, "")
    .trim();
  if (collapsed === "") return DEFAULT_TITLE;
  const chars = Array.from(collapsed);
  if (chars.length <= TITLE_MAX_CHARS) return collapsed;
  let cut = chars.slice(0, TITLE_MAX_CHARS);
  // Prefer a word boundary when one exists in the back half.
  if (chars[TITLE_MAX_CHARS] !== " ") {
    const lastSpace = cut.lastIndexOf(" ");
    if (lastSpace >= TITLE_MAX_CHARS / 2) cut = cut.slice(0, lastSpace);
  }
  return `${cut.join("").trimEnd()}\u2026`;
}

export const titleFrom = generateTitle;

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

function isConversation(value: unknown, repoId: string): value is Conversation {
  if (typeof value !== "object" || value === null) return false;
  const c = value as Record<string, unknown>;
  return (
    typeof c.id === "string" &&
    c.id !== "" &&
    c.repoId === repoId &&
    typeof c.title === "string" &&
    typeof c.createdAt === "number" &&
    Number.isFinite(c.createdAt) &&
    typeof c.updatedAt === "number" &&
    Number.isFinite(c.updatedAt) &&
    Array.isArray(c.turns) &&
    c.turns.every((t) => isStoredTurn(t, repoId)) &&
    (c.repoRevision === undefined ||
      (typeof c.repoRevision === "number" && Number.isFinite(c.repoRevision)))
  );
}

function emptyIndex(): HistoryIndex {
  return { version: 1, repos: {} };
}

function emptyRepo(): RepoHistory {
  return { conversations: [], activeConversationId: null, migrated: false };
}

/** Validate an arbitrary parsed value into an index, keeping every valid record. */
export function sanitizeIndex(parsed: unknown): HistoryIndex {
  const index = emptyIndex();
  if (typeof parsed !== "object" || parsed === null) return index;
  const p = parsed as Record<string, unknown>;
  if (p.version !== 1 || typeof p.repos !== "object" || p.repos === null || Array.isArray(p.repos)) {
    return index;
  }
  for (const [repoId, rawRepo] of Object.entries(p.repos as Record<string, unknown>)) {
    if (repoId === "" || repoId === "__proto__" || typeof rawRepo !== "object" || rawRepo === null) continue;
    const r = rawRepo as Record<string, unknown>;
    const seen = new Set<string>();
    const conversations: Conversation[] = [];
    if (Array.isArray(r.conversations)) {
      for (const c of r.conversations) {
        if (isConversation(c, repoId) && !seen.has(c.id)) {
          seen.add(c.id);
          conversations.push(c);
        }
      }
    }
    const active =
      typeof r.activeConversationId === "string" && seen.has(r.activeConversationId)
        ? r.activeConversationId
        : null;
    index.repos[repoId] = {
      conversations,
      activeConversationId: active,
      migrated: r.migrated === true,
    };
  }
  return index;
}

// ---------------------------------------------------------------------------
// Index load and save
// ---------------------------------------------------------------------------

/** Read and validate the index. Corrupt JSON removes the key and yields an empty index. Never throws. */
export function loadIndex(): HistoryIndex {
  const raw = readRaw();
  if (raw === null) return emptyIndex();
  try {
    return sanitizeIndex(JSON.parse(raw));
  } catch {
    removeRaw();
    return emptyIndex();
  }
}

function removeLeastRecentlyUpdated(index: HistoryIndex): HistoryIndex {
  let victimRepo: string | null = null;
  let victim: Conversation | null = null;
  for (const [repoId, repo] of Object.entries(index.repos)) {
    for (const c of repo.conversations) {
      if (victim === null || c.updatedAt < victim.updatedAt) {
        victim = c;
        victimRepo = repoId;
      }
    }
  }
  if (victim === null || victimRepo === null) return index;
  const repo = index.repos[victimRepo];
  const v = victim;
  return {
    ...index,
    repos: {
      ...index.repos,
      [victimRepo]: {
        ...repo,
        conversations: repo.conversations.filter((c) => c.id !== v.id),
        activeConversationId: repo.activeConversationId === v.id ? null : repo.activeConversationId,
      },
    },
  };
}

function tryWrite(index: HistoryIndex): HistoryFailure | null {
  try {
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify(index));
    return null;
  } catch (err) {
    return classify(err);
  }
}

/**
 * Write the index. On any write failure, evict the least recently updated
 * conversation across all repos and retry exactly once. Returns null on
 * success or the failure reason. Never throws.
 */
export function saveIndex(index: HistoryIndex): HistoryFailure | null {
  const first = tryWrite(index);
  if (first === null) return null;
  return tryWrite(removeLeastRecentlyUpdated(index));
}

// ---------------------------------------------------------------------------
// Eviction
// ---------------------------------------------------------------------------

/** Enforce the conversation and turn bounds for one repo. Pure. */
export function evictIfNeeded(index: HistoryIndex, repoId: string): HistoryIndex {
  if (!Object.prototype.hasOwnProperty.call(index.repos, repoId)) return index;
  const repo = index.repos[repoId];
  let conversations = repo.conversations.map((c) =>
    c.turns.length > MAX_TURNS_PER_CONVERSATION
      ? { ...c, turns: c.turns.slice(-MAX_TURNS_PER_CONVERSATION) }
      : c,
  );
  if (conversations.length > MAX_CONVERSATIONS) {
    const keep = new Set(
      [...conversations]
        .sort((a, b) => b.updatedAt - a.updatedAt)
        .slice(0, MAX_CONVERSATIONS)
        .map((c) => c.id),
    );
    conversations = conversations.filter((c) => keep.has(c.id));
  }
  const active =
    repo.activeConversationId !== null && conversations.some((c) => c.id === repo.activeConversationId)
      ? repo.activeConversationId
      : null;
  return {
    ...index,
    repos: { ...index.repos, [repoId]: { ...repo, conversations, activeConversationId: active } },
  };
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function fail<T>(reason: HistoryFailure): HistoryResult<T> {
  return { ok: false, reason, value: null };
}

function commit<T>(index: HistoryIndex, value: T): HistoryResult<T> {
  const failure = saveIndex(index);
  return failure === null ? { ok: true, value } : { ok: false, reason: failure, value };
}

function repoOf(index: HistoryIndex, repoId: string): RepoHistory {
  return Object.prototype.hasOwnProperty.call(index.repos, repoId) ? index.repos[repoId] : emptyRepo();
}

function withRepo(index: HistoryIndex, repoId: string, repo: RepoHistory): HistoryIndex {
  return { ...index, repos: { ...index.repos, [repoId]: repo } };
}

/** Keep only known StoredTurn fields so nothing else can be persisted. */
function pickTurn(t: StoredTurn): StoredTurn {
  const out: StoredTurn = {
    turnId: t.turnId,
    repoId: t.repoId,
    question: t.question,
    answer: t.answer,
    citations: [...t.citations],
    timeline: t.timeline,
    at: t.at,
  };
  if (t.status !== undefined) out.status = t.status;
  if (t.timelineNote !== undefined) out.timelineNote = t.timelineNote;
  if (t.unknowns !== undefined) out.unknowns = [...t.unknowns];
  return out;
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/** Conversations of one repo, newest first. */
export function listConversations(repoId: string): Conversation[] {
  if (!repoId) return [];
  return [...repoOf(loadIndex(), repoId).conversations].sort((a, b) => b.updatedAt - a.updatedAt);
}

export function getConversation(repoId: string, id: string): Conversation | null {
  if (!repoId) return null;
  return repoOf(loadIndex(), repoId).conversations.find((c) => c.id === id) ?? null;
}

/** Create an empty conversation, make it active, and evict beyond the bound. */
export function createConversation(
  repoId: string,
  options: { repoRevision?: number } = {},
): HistoryResult<Conversation> {
  if (!repoId) return fail("invalid");
  const now = stamp();
  const conversation: Conversation = {
    id: newId(),
    repoId,
    title: DEFAULT_TITLE,
    createdAt: now,
    updatedAt: now,
    turns: [],
  };
  if (typeof options.repoRevision === "number" && Number.isFinite(options.repoRevision)) {
    conversation.repoRevision = options.repoRevision;
  }
  const index = loadIndex();
  const repo = repoOf(index, repoId);
  const next = evictIfNeeded(
    withRepo(index, repoId, {
      ...repo,
      conversations: [...repo.conversations, conversation],
      activeConversationId: conversation.id,
    }),
    repoId,
  );
  return commit(next, conversation);
}

export function renameConversation(repoId: string, id: string, title: string): HistoryResult<Conversation> {
  const clean = typeof title === "string" ? title.replace(/\s+/g, " ").trim().slice(0, RENAME_MAX_CHARS) : "";
  if (!repoId || clean === "") return fail("invalid");
  const index = loadIndex();
  const repo = repoOf(index, repoId);
  const found = repo.conversations.find((c) => c.id === id);
  if (!found) return fail("not_found");
  const updated: Conversation = { ...found, title: clean, updatedAt: stamp() };
  return commit(
    withRepo(index, repoId, {
      ...repo,
      conversations: repo.conversations.map((c) => (c.id === id ? updated : c)),
    }),
    updated,
  );
}

export function deleteConversation(repoId: string, id: string): HistoryResult<boolean> {
  if (!repoId) return fail("invalid");
  const index = loadIndex();
  const repo = repoOf(index, repoId);
  if (!repo.conversations.some((c) => c.id === id)) return fail("not_found");
  return commit(
    withRepo(index, repoId, {
      ...repo,
      conversations: repo.conversations.filter((c) => c.id !== id),
      activeConversationId: repo.activeConversationId === id ? null : repo.activeConversationId,
    }),
    true,
  );
}

/**
 * Append one turn. The turn must belong to repoId. A turn whose turnId is
 * already in the conversation is ignored (no duplicates). The first turn
 * titles an untitled conversation.
 */
export function appendTurn(
  repoId: string,
  conversationId: string,
  turn: StoredTurn,
  options: { repoRevision?: number } = {},
): HistoryResult<Conversation> {
  if (!repoId || !isStoredTurn(turn, repoId)) return fail("invalid");
  const index = loadIndex();
  const repo = repoOf(index, repoId);
  const found = repo.conversations.find((c) => c.id === conversationId);
  if (!found) return fail("not_found");
  if (found.turns.some((t) => t.turnId === turn.turnId)) return { ok: true, value: found };
  const turns = [...found.turns, pickTurn(turn)].slice(-MAX_TURNS_PER_CONVERSATION);
  const updated: Conversation = {
    ...found,
    turns,
    title: found.title === DEFAULT_TITLE ? generateTitle(turns[0]?.question) : found.title,
    updatedAt: stamp(),
  };
  if (typeof options.repoRevision === "number" && Number.isFinite(options.repoRevision)) {
    updated.repoRevision = options.repoRevision;
  }
  const next = evictIfNeeded(
    withRepo(index, repoId, {
      ...repo,
      conversations: repo.conversations.map((c) => (c.id === conversationId ? updated : c)),
    }),
    repoId,
  );
  return commit(next, updated);
}

export function getActiveConversationId(repoId: string): string | null {
  if (!repoId) return null;
  return repoOf(loadIndex(), repoId).activeConversationId;
}

/** Remember the active conversation for a repo. null clears it; an unknown id is rejected. */
export function setActiveConversationId(repoId: string, id: string | null): HistoryResult<string | null> {
  if (!repoId) return fail("invalid");
  const index = loadIndex();
  const repo = repoOf(index, repoId);
  if (id !== null && !repo.conversations.some((c) => c.id === id)) return fail("not_found");
  if (repo.activeConversationId === id) return { ok: true, value: id };
  return commit(withRepo(index, repoId, { ...repo, activeConversationId: id }), id);
}

/**
 * Move legacy sessionStorage turns (`gitkin.turns.<repoId>`) into one
 * conversation, once per repo. The legacy key is left in place. Returns the new
 * conversation, or null when nothing was migrated.
 */
export function migrateLegacyTurns(repoId: string): Conversation | null {
  if (!repoId) return null;
  const index = loadIndex();
  const repo = repoOf(index, repoId);
  if (repo.migrated) return null;
  const turns = loadTurns(repoId);
  if (turns.length === 0) return null;
  const conversation: Conversation = {
    id: newId(),
    repoId,
    title: generateTitle(turns[0].question),
    createdAt: turns[0].at,
    updatedAt: turns[turns.length - 1].at,
    turns: turns.map(pickTurn),
  };
  const next = evictIfNeeded(
    withRepo(index, repoId, {
      conversations: [...repo.conversations, conversation],
      activeConversationId: repo.activeConversationId ?? conversation.id,
      migrated: true,
    }),
    repoId,
  );
  const failure = saveIndex(next);
  return failure === null ? conversation : null;
}
