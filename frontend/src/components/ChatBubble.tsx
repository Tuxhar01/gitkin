import { forwardRef } from "react";
import CitationBadge from "./CitationBadge";
import type { CitedCommit } from "../api/client";
import "./ChatBubble.css";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface ChatBubbleProps {
  /** The user's transcribed question. */
  userText: string;
  /** The ghost's response, potentially containing [SHA:<40-hex>] tokens. */
  ghostText: string;
  /** Base URL of the source repository forwarded to each CitationBadge. */
  repoBaseUrl?: string;
  /** Validated commits for this answer; used for badge tooltips. */
  citations?: CitedCommit[];
  /** Replays this answer's audio. The button is hidden when omitted. */
  onReplay?: () => void;
  /** False while the answer audio is still arriving. */
  replayReady?: boolean;
  /** Opens the commit drawer when a citation badge is activated. */
  onCitationActivate?: (sha: string) => void;
  /** Extra content rendered under the ghost's text (e.g. a Timeline). */
  children?: React.ReactNode;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Mirrors the backend SHA_PATTERN in `backend/rag/citation.py`. */
const SHA_RE = /\[SHA:([0-9a-f]{40})\]/g;

function parseGhostText(
  text: string,
  repoBaseUrl: string | undefined,
  messages: Map<string, string>,
  onActivate?: (sha: string) => void,
): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  SHA_RE.lastIndex = 0;

  while ((match = SHA_RE.exec(text)) !== null) {
    const [token, sha] = match;
    if (match.index > lastIndex) nodes.push(text.slice(lastIndex, match.index));
    nodes.push(
      <CitationBadge
        key={`${sha}-${match.index}`}
        sha={sha}
        repoBaseUrl={repoBaseUrl}
        message={messages.get(sha)}
        onActivate={onActivate}
      />,
    );
    lastIndex = match.index + token.length;
  }
  if (lastIndex < text.length) nodes.push(text.slice(lastIndex));
  return nodes;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * ChatBubble
 *
 * Renders one conversation turn: the user's question on the right and the
 * ghost's response on the left, with inline citation badges and a replay
 * button. The forwarded ref lets the parent scroll the latest turn into view.
 *
 * Requirements: 3.3, 3.4
 */
const ChatBubble = forwardRef<HTMLDivElement, ChatBubbleProps>(function ChatBubble(
  { userText, ghostText, repoBaseUrl, citations = [], onReplay, replayReady = true, onCitationActivate, children },
  ref,
) {
  const messages = new Map(
    citations.filter((c) => c.message).map((c) => [c.sha, c.message as string]),
  );
  const ghostNodes = parseGhostText(ghostText, repoBaseUrl, messages, onCitationActivate);

  return (
    <div className="chat-bubble" ref={ref}>
      <div className="chat-bubble__turn chat-bubble__turn--user">
        <div className="chat-bubble__bubble chat-bubble__bubble--user">
          <p className="chat-bubble__text">
            {userText || <em className="chat-bubble__muted">(the ghost caught no words)</em>}
          </p>
        </div>
        <span className="chat-bubble__label" aria-hidden="true">
          You
        </span>
      </div>

      <div className="chat-bubble__turn chat-bubble__turn--ghost">
        <span className="chat-bubble__label" aria-hidden="true">
          Ghost
        </span>
        <div className="chat-bubble__bubble chat-bubble__bubble--ghost" aria-label="Ghost response">
          <p className="chat-bubble__text">
            {ghostNodes.length > 0 ? (
              ghostNodes
            ) : (
              <em className="chat-bubble__muted">(the ghost answered only in sound)</em>
            )}
          </p>
          {children}
          {onReplay && (
            <div className="chat-bubble__actions">
              <button
                type="button"
                className="chat-bubble__replay"
                onClick={onReplay}
                disabled={!replayReady}
                aria-label="Replay the ghost's answer"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M8 5v14l11-7z" />
                </svg>
                {replayReady ? "Replay" : "Capturing voice…"}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
});

export default ChatBubble;