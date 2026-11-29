/**
 * App.tsx
 *
 * Root component for NecroCommit. Composes all frontend pieces:
 *
 *  - Ingest panel: repo_path input → POST /api/ingest
 *  - Voice panel:  MicRecorder + AudioPlayer + StatusIndicator + conversation history
 *
 * Requirements: 2.1, 3.3, 4.1
 */

import { useCallback, useEffect, useRef, useState } from "react";
import AudioPlayer, { type AudioPlayerHandle } from "./components/AudioPlayer";
import ChatBubble from "./components/ChatBubble";
import CommitDrawer from "./components/CommitDrawer";
import MicRecorder from "./components/MicRecorder";
import Timeline from "./components/Timeline";
import TypedInput from "./components/TypedInput";
import StatusIndicator from "./components/StatusIndicator";
import { useVoiceChat } from "./hooks/useVoiceChat";
import "./App.css";

// ---------------------------------------------------------------------------
// Env
// ---------------------------------------------------------------------------

const REPO_BASE_URL = import.meta.env.VITE_REPO_BASE_URL ?? "";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface IngestResult {
  ingested: number;
  skipped: number;
  errors: string[];
  repo_id?: string;
  repo_name?: string;
  commit_count?: number;
}

// ---------------------------------------------------------------------------
// Copy helpers
// ---------------------------------------------------------------------------

/**
 * Turn raw backend / browser error text into ghostly but still actionable copy.
 * Unknown messages are passed through with a friendly prefix so no detail is lost.
 */
function ghostlyError(message: string): string {
  switch (message) {
    case "Audio payload is empty":
      return "The ghost heard only silence. Hold the mic a little longer, then press it again to send.";
    case "Audio payload is not a valid WebM file":
      return "That recording was unreadable. Press the mic and ask again.";
    case "Transcription service unavailable":
      return "The ghost could not make out your words. Try again in a moment.";
    case "Speech synthesis service unavailable":
      return "The ghost has lost its voice. Try again in a moment.";
    case "Response contained unverifiable citations; no answer produced":
      return "The ghost won't answer without proof. Try rephrasing your question.";
    case "The language model is rate-limited. Try again shortly.":
      return "The ghost is out of breath (rate-limited). Wait a minute, then ask again.";
    case "Transcription is rate-limited. Try again shortly.":
      return "The ghost needs a breather before it can listen again. Wait a minute, then ask.";
    case "The language model is unavailable right now. Try again shortly.":
      return "The ghost can't reach its oracle right now. Try again in a moment.";
    case "The commit store is unavailable right now. Try again shortly.":
      return "The crypt of commits is sealed right now. Try again in a moment.";
    case "Several repositories are ingested. Choose one with repo_id.":
      return "Several haunted repositories are on file. Ingest the one you want again to select it, then ask.";
    case "Unknown repository. Ingest it first or choose one from GET /repos.":
      return "That repository has been exorcised. Ingest it again, then ask.";
    case "Audio recording is too large":
      return "That recording is too long for the ghost. Keep your question short and try again.";
    case "repo_path is required":
      return "Enter the repository's full path first.";
    case "Network and device paths are not allowed":
      return "The ghost only haunts local folders. Use a local path.";
    case "repo_path is outside the allowed repository roots":
      return "That folder is outside the repositories this server is allowed to read.";
    case "Failed to fetch":
    case "Network error.":
      return "The ghost can't reach its crypt. Check that the backend is running on port 8000, then try again.";
  }
  if (message.startsWith("repo_path must be an absolute path")) {
    return "Use the repository's full path, for example C:\\Users\\you\\code\\project.";
  }
  if (/permission|NotAllowed|denied/i.test(message)) {
    return "The ghost can't hear you. Allow microphone access in your browser, then press the mic again.";
  }
  return `The séance hit a snag: ${message}`;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

async function postIngest(
  repoPath: string,
): Promise<{ ok: true; result: IngestResult } | { ok: false; message: string }> {
  try {
    const response = await fetch("/api/ingest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo_path: repoPath }),
    });

    if (!response.ok) {
      let detail = `HTTP ${response.status}: ${response.statusText}`;
      try {
        const body = (await response.json()) as Record<string, unknown>;
        if (typeof body?.detail === "string" && body.detail.length > 0) {
          detail = body.detail;
        }
      } catch {
        // body was not JSON
      }
      return { ok: false, message: detail };
    }

    const result = (await response.json()) as IngestResult;
    return { ok: true, result };
  } catch (err) {
    return {
      ok: false,
      message: err instanceof Error ? err.message : "Network error.",
    };
  }
}

// ---------------------------------------------------------------------------
// Repository status (shown in the top bar)
// ---------------------------------------------------------------------------

/** What the UI knows about the commit store in this session. */
type RepoState =
  | { kind: "unknown" }
  | { kind: "ingesting" }
  | { kind: "ingested"; name: string | null; commits: number | null; repoId: string | null }
  | { kind: "empty" }
  | { kind: "error" };

/** Fallback text the backend speaks when nothing has been ingested yet. */
const NOT_INGESTED_PREFIX = "The repository has not yet been ingested";

function repoName(path: string): string {
  const parts = path.replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function RepoStatusPill({ repo }: { repo: RepoState }) {
  let tone = "idle";
  let label: React.ReactNode = "Awaiting repository";
  if (repo.kind === "ingesting") {
    tone = "busy";
    label = "Ingesting…";
  } else if (repo.kind === "ingested") {
    tone = "ok";
    label =
      repo.name !== null ? (
        <>
          <span className="repo-pill__mono">{repo.name}</span>
          {repo.commits !== null && (
            <span className="repo-pill__meta">
              {repo.commits} commit{repo.commits !== 1 ? "s" : ""}
            </span>
          )}
        </>
      ) : (
        "Repository ingested"
      );
  } else if (repo.kind === "empty") {
    tone = "warn";
    label = "Not ingested";
  } else if (repo.kind === "error") {
    tone = "error";
    label = "Ingest failed";
  }

  return (
    <span className={`repo-pill repo-pill--${tone}`} role="status" aria-live="polite">
      <span className="repo-pill__dot" aria-hidden="true" />
      {label}
    </span>
  );
}

function TopBar({ repo }: { repo: RepoState }) {
  return (
    <header className="topbar">
      <div className="topbar__inner">
        <div className="topbar__brand">
          <svg className="topbar__mark" viewBox="0 0 28 28" aria-hidden="true" focusable="false">
            <defs>
              <linearGradient id="nc-mark" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#a78bfa" />
                <stop offset="1" stopColor="#6d28d9" />
              </linearGradient>
            </defs>
            <rect width="28" height="28" rx="8" fill="url(#nc-mark)" />
            <path
              d="M14 6.5a6 6 0 0 0-6 6V21l2-1.4 2 1.4 2-1.4 2 1.4 2-1.4 2 1.4v-8.5a6 6 0 0 0-6-6z"
              fill="#fff"
              fillOpacity="0.95"
            />
            <circle cx="11.6" cy="12.8" r="1.25" fill="#4c1d95" />
            <circle cx="16.4" cy="12.8" r="1.25" fill="#4c1d95" />
          </svg>
          <span className="topbar__name">NecroCommit</span>
        </div>

        <div className="topbar__actions">
          <RepoStatusPill repo={repo} />
          <a
            className="kiro-badge"
            href="https://kiro.dev"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="kiro-badge__spark" aria-hidden="true" />
            Powered by Kiro
          </a>
        </div>
      </div>
    </header>
  );
}

// ---------------------------------------------------------------------------
// IngestPanel
// ---------------------------------------------------------------------------

interface IngestPanelProps {
  onRepoChange: (repo: RepoState) => void;
}

function IngestPanel({ onRepoChange }: IngestPanelProps) {
  const [repoPath, setRepoPath] = useState("");
  const [loading, setLoading] = useState(false);
  const [feedback, setFeedback] = useState<{
    kind: "success" | "error";
    text: string;
    stats?: IngestResult;
  } | null>(null);

  const handleSubmit = useCallback(
    async (e: React.FormEvent) => {
      e.preventDefault();
      const path = repoPath.trim();
      if (!path) return;

      setLoading(true);
      setFeedback(null);
      onRepoChange({ kind: "ingesting" });

      const res = await postIngest(path);

      if (res.ok) {
        const { ingested, skipped, errors } = res.result;
        const summary =
          `The ghost absorbed ${ingested} new commit${ingested !== 1 ? "s" : ""}, ` +
          `skipped ${skipped} it already knew` +
          (errors.length > 0 ? `, and ${errors.length} could not be read` : "") +
          ".";
        setFeedback({
          kind: "success",
          text: `${summary} Now press the mic below and ask away.`,
          stats: res.result,
        });
        onRepoChange({
          kind: "ingested",
          name: res.result.repo_name ?? repoName(path),
          commits: res.result.commit_count ?? ingested + skipped,
          repoId: res.result.repo_id ?? null,
        });
      } else {
        setFeedback({ kind: "error", text: ghostlyError(res.message) });
        onRepoChange({ kind: "error" });
      }

      setLoading(false);
    },
    [repoPath, onRepoChange],
  );

  return (
    <section className="card ingest-panel" aria-label="Ingest repository">
      <div className="card__header">
        <span className="card__step" aria-hidden="true">01</span>
        <h2 className="ingest-panel__heading">Step 1: Feed the ghost a repository</h2>
      </div>
      <form className="ingest-panel__form" onSubmit={handleSubmit}>
        <label className="ingest-panel__label" htmlFor="repo-path">
          Local repository path
        </label>
        <div className="ingest-panel__row">
          <input
            id="repo-path"
            className="ingest-panel__input"
            type="text"
            value={repoPath}
            onChange={(e) => setRepoPath(e.target.value)}
            placeholder="/path/to/your/repo"
            disabled={loading}
            aria-required="true"
            spellCheck={false}
          />
          <button
            type="submit"
            className={[
              "ingest-panel__button",
              loading ? "ingest-panel__button--loading" : "",
            ]
              .filter(Boolean)
              .join(" ")}
            disabled={loading || repoPath.trim() === ""}
          >
            {loading ? "Digging up commits…" : "Ingest"}
          </button>
        </div>
      </form>

      {feedback && (
        <div
          className={[
            "ingest-panel__feedback",
            feedback.kind === "error"
              ? "ingest-panel__feedback--error"
              : "ingest-panel__feedback--success",
          ].join(" ")}
          role={feedback.kind === "error" ? "alert" : "status"}
        >
          {feedback.stats && (
            <dl className="ingest-stats">
              <div className="ingest-stats__item">
                <dt>new</dt>
                <dd>{feedback.stats.ingested}</dd>
              </div>
              <div className="ingest-stats__item">
                <dt>known</dt>
                <dd>{feedback.stats.skipped}</dd>
              </div>
              <div className="ingest-stats__item">
                <dt>unreadable</dt>
                <dd>{feedback.stats.errors.length}</dd>
              </div>
            </dl>
          )}
          <p className="ingest-panel__feedback-text">{feedback.text}</p>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------

export default function App() {
  // AudioPlayer imperative handle.
  const audioPlayerRef = useRef<AudioPlayerHandle>(null);

  // useVoiceChat runs the round-trip and owns the conversation history.
  // What we know about the commit store, for the top-bar pill and request scoping.
  const [repo, setRepo] = useState<RepoState>({ kind: "unknown" });
  const activeRepoId = repo.kind === "ingested" ? repo.repoId : null;

  const { status, errorMessage, notice, turns, onBlobReady, askTyped, stop, replay } = useVoiceChat(
    audioPlayerRef,
    activeRepoId,
  );

  // Recording state lives in MicRecorder; mirror it here for status and Stop.
  const [isRecording, setIsRecording] = useState(false);
  const [discardToken, setDiscardToken] = useState(0);

  // Commit drawer: one instance for the whole app.
  const [drawer, setDrawer] = useState<{ sha: string; turnId: string; repoId: string } | null>(null);
  useEffect(() => {
    setDrawer(null);
  }, [activeRepoId]);


  // Microphone and playback errors are shown alongside the hook's own errors.
  const [micError, setMicError] = useState<string | null>(null);
  const handleMicError = useCallback((err: Error) => {
    setMicError(err.message);
  }, []);
  const handlePlayerError = useCallback((err: Error) => {
    setMicError(err.message);
  }, []);
  const handleBlobReady = useCallback(
    (blob: Blob) => {
      setMicError(null);
      onBlobReady(blob);
    },
    [onBlobReady],
  );

  // Compose the status and message for StatusIndicator, merging hook + mic error.
  const rawError = errorMessage ?? micError;
  const displayError = rawError ? ghostlyError(rawError) : null;
  const displayStatus = isRecording
    ? "listening"
    : displayError && status === "idle"
      ? "error"
      : status;
  const busy = status === "transcribing" || status === "investigating";
  const canStop = isRecording || (status !== "idle" && status !== "error");

  const handleStop = useCallback(() => {
    setDiscardToken((n) => n + 1);
    stop();
  }, [stop]);

  const handleAskTyped = useCallback(
    (question: string) => {
      setMicError(null);
      askTyped(question);
    },
    [askTyped],
  );

  // Smoothly scroll the newest turn into view as soon as it is appended,
  // so the transcript is visible while its audio plays.
  const latestTurnRef = useRef<HTMLDivElement>(null);
  const latestTurn = turns.length > 0 ? turns[turns.length - 1] : null;
  const latestTurnId = latestTurn ? latestTurn.id : null;
  useEffect(() => {
    if (latestTurnId === null) return;
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    latestTurnRef.current?.scrollIntoView({
      behavior: reduceMotion ? "auto" : "smooth",
      block: "end",
    });
  }, [latestTurnId]);

  // Each answer also tells us whether the store has commits.
  useEffect(() => {
    if (!latestTurn) return;
    if (latestTurn.ghostText.startsWith(NOT_INGESTED_PREFIX)) {
      setRepo({ kind: "empty" });
    } else if (latestTurn.citations.length > 0) {
      setRepo((prev) =>
        prev.kind === "ingested" ? prev : { kind: "ingested", name: null, commits: null, repoId: null },
      );
    }
    // Keyed on the turn id: react to new turns, not to replay audio arriving later.
  }, [latestTurnId]);

  return (
    <div className="app">
      <TopBar repo={repo} />

      <main className="workspace">
        <div className="workspace__intro">
          <h1 className="app__title">Question the ghost in your git history</h1>
          <p className="app__subtitle">
            Every repository is haunted by the engineer who wrote it. Ingest a repo, then ask the ghost why things are the way they are.
          </p>
        </div>

        <div className="workspace__grid">
          <aside className="workspace__rail">
            <IngestPanel onRepoChange={setRepo} />

            <section className="card voice-panel" aria-label="Voice chat">
              <div className="card__header">
                <span className="card__step" aria-hidden="true">02</span>
                <h2 className="voice-panel__heading">Ask out loud</h2>
              </div>
              <div className="voice-panel__controls">
                <StatusIndicator
                  status={displayStatus}
                  message={displayError ?? notice ?? undefined}
                />
                <MicRecorder
                  onRecordingComplete={handleBlobReady}
                  onError={handleMicError}
                  disabled={busy}
                  onRecordingChange={setIsRecording}
                  discardToken={discardToken}
                />
              </div>
              <TypedInput
                onSubmit={handleAskTyped}
                disabled={activeRepoId === null || busy || isRecording}
              />
              <button
                type="button"
                className="voice-panel__stop"
                onClick={handleStop}
                disabled={!canStop}
                aria-label="Stop the ghost and cancel the current request"
              >
                Stop
              </button>
            </section>
          </aside>

          <section className="card transcript" aria-label="Transcript">
            <div className="transcript__header">
              <h2 className="transcript__title">Transcript</h2>
              <span className="transcript__count">
                {turns.length} turn{turns.length !== 1 ? "s" : ""}
              </span>
            </div>

            {turns.length > 0 && (
              <div
                className="voice-panel__history"
                aria-label="Conversation history"
                aria-live="polite"
              >
                {turns.map((turn, i) => {
                  const turnRepoId = turn.repoId ?? activeRepoId;
                  const openDrawer = (sha: string) => {
                    if (turnRepoId) setDrawer({ sha, turnId: turn.turnId, repoId: turnRepoId });
                  };
                  return (
                  <ChatBubble
                    key={turn.id}
                    ref={i === turns.length - 1 ? latestTurnRef : undefined}
                    userText={turn.userText}
                    ghostText={turn.ghostText}
                    citations={turn.citations}
                    repoBaseUrl={REPO_BASE_URL || undefined}
                    onReplay={() => replay(turn.turnId ?? turn.ghostText)}
                    replayReady={!busy}
                    onCitationActivate={openDrawer}
                  >
                    {turn.timeline.length > 0 && (
                      <Timeline
                        entries={turn.timeline}
                        unknowns={turn.unknowns}
                        orderNote={turn.timelineNote}
                        onNodeClick={openDrawer}
                      />
                    )}
                  </ChatBubble>
                  );
                })}
              </div>
            )}

            {turns.length === 0 && (
              <div className="transcript__empty">
                <svg className="transcript__ghost" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
                  <path d="M24 6c-8.3 0-15 6.7-15 15v21l5-3.5 5 3.5 5-3.5 5 3.5 5-3.5 5 3.5V21c0-8.3-6.7-15-15-15z" />
                  <circle cx="18.5" cy="21" r="2.4" />
                  <circle cx="29.5" cy="21" r="2.4" />
                </svg>
                <p className="voice-panel__empty">
                  The ghost is waiting. Ingest a repository in step 1, then press the microphone in step 2 and ask your question aloud.
                </p>
              </div>
            )}
          </section>
        </div>
      </main>

      <CommitDrawer
        open={drawer !== null}
        repoId={drawer?.repoId ?? ""}
        sha={drawer?.sha ?? ""}
        turnId={drawer?.turnId}
        onClose={() => setDrawer(null)}
      />

      {/* AudioPlayer is invisible; it only pumps audio to the browser. */}
      <AudioPlayer
        ref={audioPlayerRef}
        onError={handlePlayerError}
      />
    </div>
  );
}