import { useEffect, useRef, useState } from "react";
import "./CitationBadge.css";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface CitationBadgeProps {
  /** Full 40-character commit SHA. */
  sha: string;
  /** Base URL of the source repository (e.g. "https://github.com/owner/repo").
   *  When present the badge links to `{repoBaseUrl}/commit/{sha}`.
   *  When absent, clicking the badge copies the full SHA. */
  repoBaseUrl?: string;
  /** Optional commit subject line shown in the tooltip. */
  message?: string;
  /** When provided, clicking the badge opens the commit drawer via `onActivate(sha)`
   *  instead of linking out or copying. Copying stays available through a small
   *  secondary button next to the badge; the external link moves into the drawer. */
  onActivate?: (sha: string) => void;
}

/** Returns the first 7 characters of the SHA, the conventional short form. */
function shortSha(sha: string): string {
  return sha.slice(0, 7);
}

type CopyState = "idle" | "copied" | "failed";

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * CitationBadge
 *
 * Renders one `[SHA:<value>]` citation as a high-contrast inline badge
 * labelled `SHA:<short sha>`. The tooltip shows the full SHA (and commit
 * subject when known). Links to the commit when `repoBaseUrl` is set;
 * otherwise a click copies the full SHA to the clipboard.
 *
 * Requirements: 3.3, 3.4
 */
export default function CitationBadge({ sha, repoBaseUrl, message, onActivate }: CitationBadgeProps) {
  const label = `SHA:${shortSha(sha)}`;
  const title = message ? `${sha}\n${message}` : sha;
  const [copy, setCopy] = useState<CopyState>("idle");
  const timerRef = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timerRef.current), []);

  if (onActivate) {
    const doCopy = async () => {
      let next: CopyState = "copied";
      try {
        await navigator.clipboard.writeText(sha);
      } catch {
        next = "failed";
      }
      setCopy(next);
      window.clearTimeout(timerRef.current);
      timerRef.current = window.setTimeout(() => setCopy("idle"), 1500);
    };
    return (
      <span className="citation-badge-group">
        <button
          type="button"
          className="citation-badge citation-badge--open"
          title={`${title}\nClick to view commit details`}
          aria-label={`View commit ${shortSha(sha)}`}
          aria-haspopup="dialog"
          onClick={() => onActivate(sha)}
        >
          {label}
        </button>
        <button
          type="button"
          className={`citation-badge citation-badge--copy-mini citation-badge--${copy}`}
          title="Copy full SHA"
          aria-label={`Commit ${shortSha(sha)}. Copy full SHA`}
          onClick={doCopy}
        >
          {copy === "copied" ? "✓" : copy === "failed" ? "!" : "⧉"}
          <span className="citation-badge__sr" aria-live="polite">
            {copy === "copied" ? "Full SHA copied" : ""}
          </span>
        </button>
      </span>
    );
  }

  if (repoBaseUrl) {
    return (
      <a
        className="citation-badge"
        href={`${repoBaseUrl}/commit/${sha}`}
        target="_blank"
        rel="noopener noreferrer"
        title={title}
        aria-label={`View commit ${shortSha(sha)}`}
      >
        {label}
      </a>
    );
  }

  const handleCopy = async () => {
    let next: CopyState = "copied";
    try {
      await navigator.clipboard.writeText(sha);
    } catch {
      next = "failed";
    }
    setCopy(next);
    window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setCopy("idle"), 1500);
  };

  return (
    <button
      type="button"
      className={`citation-badge citation-badge--copy citation-badge--${copy}`}
      title={`${title}\nClick to copy the full SHA`}
      aria-label={`Commit ${shortSha(sha)}. Copy full SHA`}
      onClick={handleCopy}
    >
      {copy === "copied" ? "Copied" : copy === "failed" ? "Copy failed" : label}
      <span className="citation-badge__sr" aria-live="polite">
        {copy === "copied" ? "Full SHA copied" : ""}
      </span>
    </button>
  );
}