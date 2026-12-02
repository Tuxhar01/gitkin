import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { ApiError, getCommit } from "../api/client";
import type { CommitDetail, DiffFile } from "../api/client";
import "./CommitDrawer.css";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface CommitDrawerProps {
  open: boolean;
  repoId: string;
  /** Full commit SHA to show. */
  sha: string;
  /** Turn whose evidence should be shown; omit for a plain commit view. */
  turnId?: string | null;
  onClose: () => void;
}

const REPO_BASE_URL: string = import.meta.env.VITE_REPO_BASE_URL ?? "";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

type LoadState =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; detail: CommitDetail };

/** Shown when the commit is gone (404), e.g. for a citation in a restored conversation. */
export const EVIDENCE_UNAVAILABLE = "Evidence for this commit is no longer available.";

const LINE_PREFIX = { add: "+", del: "-", ctx: " " } as const;

// ---------------------------------------------------------------------------
// Diff rendering. All text goes through JSX text nodes (never HTML).
// ---------------------------------------------------------------------------

function DiffFileView({ file }: { file: DiffFile }) {
  const renamed = file.old_path && file.old_path !== file.path;
  return (
    <section className="commit-drawer__file">
      <h4 className="commit-drawer__file-path">
        <span className="commit-drawer__file-status">{file.status}</span>
        <code>{renamed ? `${file.old_path} → ${file.path}` : file.path}</code>
      </h4>
      {file.hunks.map((hunk, hi) => (
        <pre className="commit-drawer__hunk" key={hi}>
          <span className="commit-drawer__hunk-header">{hunk.header}</span>
          {hunk.lines.map((line, li) => {
            const prefix = LINE_PREFIX[line.kind] ?? " ";
            return (
              <span
                key={li}
                className={`commit-drawer__line commit-drawer__line--${line.kind}`}
              >
                {line.highlight ? (
                  <mark className="commit-drawer__mark">
                    {prefix}
                    {line.text}
                  </mark>
                ) : (
                  <>
                    {prefix}
                    {line.text}
                  </>
                )}
              </span>
            );
          })}
        </pre>
      ))}
      {file.truncated && (
        <p className="commit-drawer__note">
          Diff truncated ({file.lines_total} lines in total).
        </p>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * CommitDrawer
 *
 * Modal side panel showing one commit. "Evidence used in this answer" is kept
 * apart from "Full commit context" so retrieved evidence is never confused
 * with the rest of the commit. Focus moves into the panel on open, Tab and
 * Shift+Tab are trapped, Esc closes, and focus returns to the trigger.
 *
 * Requirements: 8.1-8.8, 9.1, 9.2
 */
export default function CommitDrawer({ open, repoId, sha, turnId, onClose }: CommitDrawerProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLElement | null>(null);
  const copyTimer = useRef<number | undefined>(undefined);
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [copied, setCopied] = useState<"idle" | "copied" | "failed">("idle");

  // Focus management: remember the trigger, focus the panel, restore on close.
  useEffect(() => {
    if (!open) return;
    triggerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    panelRef.current?.focus();
    return () => {
      const el = triggerRef.current;
      triggerRef.current = null;
      if (el && el.isConnected) el.focus();
    };
  }, [open]);

  // Fetch; abort on close or when the inputs change.
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setState({ kind: "loading" });
    getCommit(repoId, sha, turnId, controller.signal)
      .then((detail) => {
        if (!controller.signal.aborted) setState({ kind: "ready", detail });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        setState({
          kind: "error",
          message:
            err instanceof ApiError && err.status === 404
              ? EVIDENCE_UNAVAILABLE
              : err instanceof Error
                ? err.message
                : "Could not load this commit.",
        });
      });
    return () => controller.abort();
  }, [open, repoId, sha, turnId]);

  useEffect(() => () => window.clearTimeout(copyTimer.current), []);
  useEffect(() => setCopied("idle"), [sha]);

  const handleKeyDown = useCallback(
    (e: ReactKeyboardEvent<HTMLDivElement>) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
        return;
      }
      if (e.key !== "Tab") return;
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
    [onClose],
  );

  const handleCopy = async () => {
    let next: "copied" | "failed" = "copied";
    try {
      await navigator.clipboard.writeText(sha);
    } catch {
      next = "failed";
    }
    setCopied(next);
    window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopied("idle"), 1500);
  };

  if (!open) return null;

  const detail = state.kind === "ready" ? state.detail : null;
  const evidence = detail?.evidence ?? null;

  return (
    <div className="commit-drawer__backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={panelRef}
        className="commit-drawer"
        data-state="open"
        role="dialog"
        aria-modal="true"
        aria-labelledby="commit-drawer-title"
        tabIndex={-1}
        onKeyDown={handleKeyDown}
      >
        <header className="commit-drawer__header">
          <div className="commit-drawer__title-row">
            <h2 id="commit-drawer-title" className="commit-drawer__title">
              Commit
            </h2>
            <button type="button" className="commit-drawer__btn" onClick={onClose} aria-label="Close commit details">
              Close
            </button>
          </div>
          <div className="commit-drawer__sha-row">
            <code className="commit-drawer__sha">{sha}</code>
            <button type="button" className="commit-drawer__btn" onClick={handleCopy} aria-label="Copy full SHA">
              {copied === "copied" ? "Copied" : copied === "failed" ? "Copy failed" : "Copy"}
            </button>
            {REPO_BASE_URL && (
              <a
                className="commit-drawer__btn"
                href={`${REPO_BASE_URL}/commit/${sha}`}
                target="_blank"
                rel="noopener noreferrer"
              >
                View on GitHub
              </a>
            )}
          </div>
        </header>

        <div className="commit-drawer__body gk-scroll" aria-busy={state.kind === "loading"}>
          {state.kind === "loading" && (
            <p className="commit-drawer__status" role="status">
              Loading commit…
            </p>
          )}
          {state.kind === "error" && (
            <p className="commit-drawer__status commit-drawer__status--error" role="alert">
              {state.message}
            </p>
          )}

          {detail && (
            <>
              <section className="commit-drawer__section" aria-labelledby="commit-drawer-evidence">
                <h3 id="commit-drawer-evidence" className="commit-drawer__heading">
                  Evidence used in this answer
                </h3>
                {evidence ? (
                  <>
                    <p className="commit-drawer__badges">
                      <span
                        className={`commit-drawer__pill ${evidence.cited ? "commit-drawer__pill--cited" : ""}`}
                      >
                        {evidence.cited ? "Cited in the answer" : "Retrieved, not cited"}
                      </span>
                      {evidence.cited && evidence.retrieved && (
                        <span className="commit-drawer__pill">Retrieved</span>
                      )}
                    </p>
                    {evidence.claims.length > 0 ? (
                      <ul className="commit-drawer__claims">
                        {evidence.claims.map((claim, i) => (
                          <li key={i}>
                            <span>{claim.text}</span>
                            {claim.basis && <span className="commit-drawer__pill">{claim.basis}</span>}
                            {claim.quote && (
                              <blockquote className="commit-drawer__quote">{claim.quote}</blockquote>
                            )}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="commit-drawer__muted">No claims cite this commit.</p>
                    )}
                    {evidence.excerpt && <pre className="commit-drawer__excerpt">{evidence.excerpt}</pre>}
                  </>
                ) : (
                  <p className="commit-drawer__muted">No answer evidence for this turn.</p>
                )}
              </section>

              <section className="commit-drawer__section" aria-labelledby="commit-drawer-context">
                <h3 id="commit-drawer-context" className="commit-drawer__heading">
                  Full commit context
                </h3>
                <dl className="commit-drawer__meta">
                  <dt>Author</dt>
                  <dd>{detail.author}</dd>
                  <dt>Date</dt>
                  <dd>
                    <time dateTime={detail.timestamp}>{detail.timestamp}</time>
                  </dd>
                </dl>
                <pre className="commit-drawer__message">{detail.message}</pre>
                <p className="commit-drawer__muted">
                  {detail.files.length} changed {detail.files.length === 1 ? "file" : "files"}
                  {detail.highlighted_lines > 0 && (
                    <>
                      {" · "}
                      {detail.highlighted_lines} highlighted {detail.highlighted_lines === 1 ? "line" : "lines"}{" "}
                      quoted in the answer
                    </>
                  )}
                </p>
                {detail.truncated && (
                  <p className="commit-drawer__note">This commit is large; the diff is truncated.</p>
                )}
                {detail.files.map((file, i) => (
                  <DiffFileView key={`${file.path}:${i}`} file={file} />
                ))}
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
