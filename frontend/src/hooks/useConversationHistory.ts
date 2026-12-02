/**
 * useConversationHistory.ts
 *
 * Thin reactive wrapper around the History_Store (lib/history.ts) for one
 * repository. It re-reads the store after its own mutations and never sends
 * anything to the network. There is no cross-tab sync.
 *
 * - On a repository change (layout effect, so nothing of the previous repo is
 *   painted) it migrates legacy turns once, then selects the saved active
 *   conversation or creates a new one.
 * - Deleting a conversation never touches the repository, /repos or ChromaDB.
 *
 * Requirements: 78.10 - 78.18, 78.22, 78.25
 */

import { useCallback, useLayoutEffect, useRef, useState } from "react";
import {
  appendTurn,
  createConversation,
  deleteConversation,
  getActiveConversationId,
  getConversation,
  listConversations,
  migrateLegacyTurns,
  renameConversation,
  setActiveConversationId,
  type Conversation,
  type HistoryFailure,
} from "../lib/history";
import type { StoredTurn } from "../lib/storage";

export interface ConversationHistory {
  /** Conversations of the active repository, newest first. Empty with no repository. */
  conversations: Conversation[];
  /** Id of the conversation shown in the transcript, or null with no repository. */
  activeId: string | null;
  /** The active conversation as last read from the store. */
  active: Conversation | null;
  /** Switch to an existing conversation. Returns false when it no longer exists. */
  select: (id: string) => boolean;
  /**
   * Start a new conversation. Reuses the active one when it has no turns yet,
   * so repeated "New chat" never piles up empty conversations.
   */
  startNew: () => Conversation | null;
  rename: (id: string, title: string) => boolean;
  /** Delete one conversation. If it was active, the newest remaining (or a fresh one) becomes active. */
  remove: (id: string) => void;
  /**
   * Append a finished turn to the conversation it started in. Returns the
   * failure reason when it could not be saved, otherwise null.
   */
  append: (
    repoId: string,
    conversationId: string,
    turn: StoredTurn,
    repoRevision?: number | null,
  ) => HistoryFailure | null;
  /** Re-read the store (e.g. after a turn was appended). */
  refresh: () => void;
}

export function useConversationHistory(
  repoId: string | null,
  /** Current commit count of the repository, if known. Stored as `repoRevision`. */
  revision: number | null = null,
): ConversationHistory {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [active, setActive] = useState<Conversation | null>(null);

  const repoIdRef = useRef(repoId);
  repoIdRef.current = repoId;
  const revisionRef = useRef(revision);
  revisionRef.current = revision;

  const readAll = useCallback((forRepo: string | null, preferredId?: string | null) => {
    if (forRepo === null) {
      setConversations([]);
      setActiveId(null);
      setActive(null);
      return;
    }
    const list = listConversations(forRepo);
    const id = preferredId !== undefined ? preferredId : getActiveConversationId(forRepo);
    setConversations(list);
    setActiveId(id);
    setActive(id === null ? null : (list.find((c) => c.id === id) ?? null));
  }, []);

  const freshConversation = useCallback((forRepo: string): Conversation | null => {
    const rev = revisionRef.current;
    const created = createConversation(forRepo, typeof rev === "number" ? { repoRevision: rev } : {});
    return created.value;
  }, []);

  // Repository change: migrate once, then restore the active conversation or start one.
  useLayoutEffect(() => {
    if (repoId === null) {
      readAll(null);
      return;
    }
    migrateLegacyTurns(repoId);
    const savedId = getActiveConversationId(repoId);
    const saved = savedId === null ? null : getConversation(repoId, savedId);
    if (saved === null) freshConversation(repoId);
    readAll(repoId);
  }, [repoId, readAll, freshConversation]);

  const refresh = useCallback(() => readAll(repoIdRef.current), [readAll]);

  const select = useCallback(
    (id: string) => {
      const rid = repoIdRef.current;
      if (rid === null || getConversation(rid, id) === null) return false;
      setActiveConversationId(rid, id);
      readAll(rid, id);
      return true;
    },
    [readAll],
  );

  const startNew = useCallback((): Conversation | null => {
    const rid = repoIdRef.current;
    if (rid === null) return null;
    const currentId = getActiveConversationId(rid);
    const current = currentId === null ? null : getConversation(rid, currentId);
    if (current !== null && current.turns.length === 0) {
      readAll(rid, current.id);
      return current;
    }
    const created = freshConversation(rid);
    readAll(rid);
    return created;
  }, [readAll, freshConversation]);

  const rename = useCallback(
    (id: string, title: string) => {
      const rid = repoIdRef.current;
      if (rid === null) return false;
      const result = renameConversation(rid, id, title);
      readAll(rid);
      return result.value !== null;
    },
    [readAll],
  );

  const remove = useCallback(
    (id: string) => {
      const rid = repoIdRef.current;
      if (rid === null) return;
      const wasActive = getActiveConversationId(rid) === id;
      deleteConversation(rid, id);
      if (wasActive) {
        const next = listConversations(rid)[0];
        if (next) setActiveConversationId(rid, next.id);
        else freshConversation(rid);
      }
      readAll(rid);
    },
    [readAll, freshConversation],
  );

  const append = useCallback(
    (forRepo: string, conversationId: string, turn: StoredTurn, repoRevision?: number | null) => {
      // The revision is fixed by the first answer, so later turns never hide a stale conversation.
      const existing = getConversation(forRepo, conversationId);
      const setRevision =
        typeof repoRevision === "number" && (existing === null || existing.turns.length === 0 || existing.repoRevision === undefined);
      const result = appendTurn(forRepo, conversationId, turn, setRevision ? { repoRevision } : {});
      if (repoIdRef.current === forRepo) readAll(forRepo);
      return result.ok ? null : (result.reason ?? "unavailable");
    },
    [readAll],
  );

  return { conversations, activeId, active, select, startNew, rename, remove, append, refresh };
}
