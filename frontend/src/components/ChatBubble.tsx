import { forwardRef } from "react";
import CitationBadge from "./CitationBadge";
import type { CitedCommit } from "../api/client";
import { evidenceSummary } from "../lib/answerFormat";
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
  /** Answer status (answered | partial | unknown | not_ingested); refusals hide the evidence summary. */
  status?: string;
  /** Extra actions shown next to Replay (e.g. Copy). */
  actions?: React.ReactNode;
  /** Extra content rendered under the actions row (e.g. a Timeline). */
  children?: React.ReactNode;
  /**
   * "new" for a turn added in this session: it gets the one-time reveal. Leave it undefined for
   * restored or rehydrated turns, which render without animation.
   */
  turnOrigin?: "new";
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
  { userText, ghostText, repoBaseUrl, citations = [], onReplay, replayReady = true, onCitationActivate, status, actions, children, turnOrigin },
  ref,
) {
  const summary = evidenceSummary(citations, status);
  const messages = new Map(
    citations.filter((c) => c.message).map((c) => [c.sha, c.message as string]),
  );
  const ghostNodes = parseGhostText(ghostText, repoBaseUrl, messages, onCitationActivate);

  return (
    <div className="chat-bubble" ref={ref} data-turn-origin={turnOrigin}>
      <div className="chat-bubble__turn chat-bubble__turn--user">
        <div className="chat-bubble__bubble chat-bubble__bubble--user">
          <p className="chat-bubble__text">
            {userText || <em className="chat-bubble__muted">(Kin caught no words)</em>}
          </p>
        </div>
        <span className="chat-bubble__label" aria-hidden="true">
          You
        </span>
      </div>

      <div className="chat-bubble__turn chat-bubble__turn--ghost">
        <span className="chat-bubble__label" aria-hidden="true">
          Kin
        </span>
        <div className="chat-bubble__bubble chat-bubble__bubble--ghost" aria-label="Kin response">
          <p className="chat-bubble__text">
            {ghostNodes.length > 0 ? (
              ghostNodes
            ) : (
              <em className="chat-bubble__muted">(Kin answered only in sound)</em>
            )}
          </p>
          {(onReplay || actions || summary) && (
            <div className="chat-bubble__actions">
              {summary && (
                <span className="chat-bubble__evidence" data-testid="evidence-summary">
                  {summary}
                </span>
              )}
              <div className="chat-bubble__action-group">
                {onReplay && (
                  <button
                    type="button"
                    className="chat-bubble__replay"
                    onClick={onReplay}
                    disabled={!replayReady}
                    aria-label="Replay Kin's answer"
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                      <path d="M8 5v14l11-7z" />
                    </svg>
                    {replayReady ? "Replay" : "Capturing voice…"}
                  </button>
                )}
                {actions}
              </div>
            </div>
          )}
          {children}
        </div>
      </div>
    </div>
  );
});

export default ChatBubble;