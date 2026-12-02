import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import type { Conversation } from "../lib/history";
import { useScrollEdges } from "../hooks/useScrollEdges";
import "./HistoryPanel.css";

// ---------------------------------------------------------------------------
// Pure helpers (exported for tests)
// ---------------------------------------------------------------------------

export type HistoryGroupName = "Today" | "Yesterday" | "Earlier";

export interface HistoryGroup {
  name: HistoryGroupName;
  items: Conversation[];
}

function startOfDay(ms: number): number {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

/** Newest first by updatedAt, grouped by local calendar day against `now`. Empty groups are omitted. */
export function groupConversations(list: readonly Conversation[], now: number): HistoryGroup[] {
  const today = startOfDay(now);
  const yesterday = startOfDay(today - 1);
  const groups: Record<HistoryGroupName, Conversation[]> = { Today: [], Yesterday: [], Earlier: [] };
  for (const c of [...list].sort((a, b) => b.updatedAt - a.updatedAt)) {
    const day = startOfDay(c.updatedAt);
    if (day >= today) groups.Today.push(c);
    else if (day >= yesterday) groups.Yesterday.push(c);
    else groups.Earlier.push(c);
  }
  return (["Today", "Yesterday", "Earlier"] as const)
    .filter((name) => groups[name].length > 0)
    .map((name) => ({ name, items: groups[name] }));
}

/** Short relative time: "just now", "5 min ago", "3 h ago", otherwise the date. */
export function relativeTime(at: number, now: number): string {
  const diff = now - at;
  if (diff < 60_000) return "just now";
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} min ago`;
  if (startOfDay(at) === startOfDay(now) && diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} h ago`;
  return formatSavedDate(at);
}

/** Calendar date used by the "Saved answer" marker and older history rows. */
export function formatSavedDate(at: number): string {
  return new Date(at).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export interface HistoryPanelProps {
  open: boolean;
  /** Below 899px: modal dialog with a focus trap and a backdrop. Otherwise a slide-over in the transcript card. */
  drawer: boolean;
  conversations: readonly Conversation[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNewChat: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onClose: () => void;
  /** Clock override for tests. */
  now?: number;
}

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export default function HistoryPanel({
  open,
  drawer,
  conversations,
  activeId,
  onSelect,
  onNewChat,
  onRename,
  onDelete,
  onClose,
  now,
}: HistoryPanelProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLElement | null>(null);
  const [filter, setFilter] = useState("");
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const renameDone = useRef(false);
  const [announcement, setAnnouncement] = useState("");
  const listEdgesRef = useScrollEdges();

  // Focus management: remember the trigger, focus the panel, restore on close.
  useEffect(() => {
    if (!open) return;
    triggerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    panelRef.current?.focus();
    return () => {
      const el = triggerRef.current;
      triggerRef.current = null;
      setFilter("");
      setRenamingId(null);
      setConfirmingId(null);
      setAnnouncement("");
      if (el && el.isConnected) el.focus();
    };
  }, [open]);

  const clock = now ?? Date.now();
  const needle = filter.trim().toLowerCase();
  const visible = useMemo(
    () => (needle === "" ? conversations : conversations.filter((c) => c.title.toLowerCase().includes(needle))),
    [conversations, needle],
  );
  const groups = useMemo(() => groupConversations(visible, clock), [visible, clock]);

  const itemButtons = useCallback(
    () => Array.from(panelRef.current?.querySelectorAll<HTMLElement>("[data-history-item]") ?? []),
    [],
  );

  const handleKeyDown = useCallback(
    (e: ReactKeyboardEvent<HTMLDivElement>) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
        return;
      }
      if ((e.key === "ArrowDown" || e.key === "ArrowUp") && e.target instanceof HTMLElement && e.target.hasAttribute("data-history-item")) {
        const items = itemButtons();
        const at = items.indexOf(e.target);
        if (at === -1) return;
        e.preventDefault();
        const next = e.key === "ArrowDown" ? Math.min(items.length - 1, at + 1) : Math.max(0, at - 1);
        items[next]?.focus();
        return;
      }
      if (!drawer || e.key !== "Tab") return;
      const panel = panelRef.current;
      if (!panel) return;
      const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (items.length === 0) {
        e.preventDefault();
        panel.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || active === panel)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      } else if (!panel.contains(active)) {
        e.preventDefault();
        first.focus();
      }
    },
    [drawer, onClose, itemButtons],
  );

  const startRename = (c: Conversation) => {
    renameDone.current = false;
    setConfirmingId(null);
    setRenamingId(c.id);
    setRenameValue(c.title);
  };

  const finishRename = (c: Conversation, save: boolean) => {
    if (renameDone.current) return;
    renameDone.current = true;
    setRenamingId(null);
    const next = renameValue.replace(/\s+/g, " ").trim();
    if (save && next !== "" && next !== c.title) onRename(c.id, next);
  };

  if (!open) return null;

  const panel = (
    <div
      ref={panelRef}
      className={`history-panel${drawer ? " history-panel--drawer" : " history-panel--slide"}`}
      {...(drawer
        ? { role: "dialog", "aria-modal": true, "aria-labelledby": "history-panel-title" }
        : { role: "region", "aria-labelledby": "history-panel-title" })}
      tabIndex={-1}
      onKeyDown={handleKeyDown}
      data-state="open"
      data-testid="history-panel"
    >
      <header className="history-panel__header">
        <h2 id="history-panel-title" className="history-panel__title">
          Saved conversations
        </h2>
        <button type="button" className="history-panel__btn" onClick={onClose} aria-label="Close saved conversations">
          Close
        </button>
      </header>

      <div className="history-panel__tools">
        <button
          type="button"
          className="history-panel__new"
          onClick={() => {
            onNewChat();
            onClose();
          }}
        >
          New chat
        </button>
        {conversations.length > 0 && (
          <input
            type="search"
            className="history-panel__filter"
            placeholder="Filter by title"
            aria-label="Filter conversations"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            spellCheck={false}
          />
        )}
      </div>

      <div ref={listEdgesRef} className="history-panel__list gk-scroll gk-fade-y">
        {conversations.length === 0 && (
          <p className="history-panel__empty">No saved conversations yet. Ask Kin something and it will appear here.</p>
        )}
        {conversations.length > 0 && groups.length === 0 && (
          <p className="history-panel__empty">No conversations match that filter.</p>
        )}
        {groups.map((group) => (
          <section key={group.name} className="history-panel__group" aria-label={group.name}>
            <h3 className="history-panel__group-title">{group.name}</h3>
            <ul className="history-panel__items">
              {group.items.map((c) => {
                const isActive = c.id === activeId;
                return (
                  <li key={c.id} className={`history-panel__item${isActive ? " history-panel__item--active" : ""}`}>
                    {renamingId === c.id ? (
                      <input
                        className="history-panel__rename"
                        aria-label={`Rename ${c.title}`}
                        value={renameValue}
                        autoFocus
                        maxLength={120}
                        onChange={(e) => setRenameValue(e.target.value)}
                        onBlur={() => finishRename(c, true)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            finishRename(c, true);
                          } else if (e.key === "Escape") {
                            e.preventDefault();
                            e.stopPropagation();
                            finishRename(c, false);
                          }
                        }}
                      />
                    ) : (
                      <button
                        type="button"
                        className="history-panel__open"
                        data-history-item
                        aria-current={isActive ? "true" : undefined}
                        onClick={() => {
                          onSelect(c.id);
                          onClose();
                        }}
                      >
                        <span className="history-panel__item-title">{c.title}</span>
                        <span className="history-panel__item-time">{relativeTime(c.updatedAt, clock)}</span>
                      </button>
                    )}

                    {confirmingId === c.id ? (
                      <div className="history-panel__confirm" role="group" aria-label="Confirm delete">
                        <span className="history-panel__confirm-text" role="alert">Delete this conversation?</span>
                        <button
                          type="button"
                          className="history-panel__btn history-panel__btn--danger"
                          onClick={() => {
                            setConfirmingId(null);
                            setAnnouncement(`Deleted conversation: ${c.title}`);
                            onDelete(c.id);
                          }}
                        >
                          Delete
                        </button>
                        <button type="button" className="history-panel__btn" onClick={() => setConfirmingId(null)}>
                          Cancel
                        </button>
                      </div>
                    ) : (
                      renamingId !== c.id && (
                        <div className="history-panel__actions">
                          <button
                            type="button"
                            className="history-panel__btn"
                            aria-label={`Rename ${c.title}`}
                            onClick={() => startRename(c)}
                          >
                            Rename
                          </button>
                          <button
                            type="button"
                            className="history-panel__btn"
                            aria-label={`Delete ${c.title}`}
                            onClick={() => {
                              setRenamingId(null);
                              setConfirmingId(c.id);
                            }}
                          >
                            Delete
                          </button>
                        </div>
                      )
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>

      <p className="sr-only" role="status" aria-live="polite" data-testid="history-announce">
        {announcement}
      </p>
      <footer className="history-panel__footer">Saved in this browser only. Contains repository-derived text.</footer>
    </div>
  );

  if (!drawer) return panel;
  return (
    <div className="history-panel__backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      {panel}
    </div>
  );
}
