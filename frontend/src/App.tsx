/**
 * App.tsx
 *
 * Root component for GitKin. Composes all frontend pieces:
 *
 *  - Ingest panel: repo_path input → POST /api/ingest
 *  - Voice panel:  MicRecorder + AudioPlayer + StatusIndicator + conversation history
 *
 * Requirements: 2.1, 3.3, 4.1
 */

import { useCallback, useEffect, useId, useLayoutEffect, useReducer, useRef, useState } from "react";
import AudioPlayer, { type AudioPlayerHandle } from "./components/AudioPlayer";
import ChatBubble from "./components/ChatBubble";
import CommitDrawer from "./components/CommitDrawer";
import Logo from "./components/Logo";
import MicRecorder from "./components/MicRecorder";
import Timeline from "./components/Timeline";
import TypedInput from "./components/TypedInput";
import StatusIndicator from "./components/StatusIndicator";
import StarterQuestions from "./components/StarterQuestions";
import { listRepos, type CitedCommit } from "./api/client";
import HistoryPanel, { formatSavedDate } from "./components/HistoryPanel";
import { useConversationHistory } from "./hooks/useConversationHistory";
import { useNarrowViewport } from "./hooks/useNarrowViewport";
import { useEntranceOnce } from "./hooks/useEntranceOnce";
import { useScrollEdges } from "./hooks/useScrollEdges";
import { useVoiceChat, type TurnOrigin, type VoiceTurn } from "./hooks/useVoiceChat";
import CopyAnswerButton from "./components/CopyAnswerButton";
import VoiceRepliesToggle from "./components/VoiceRepliesToggle";
import { formatAnswerForCopy } from "./lib/answerFormat";
import { getConversation } from "./lib/history";
import { loadVoiceReplies, saveVoiceReplies } from "./lib/prefs";
import DemoLogin from "./components/DemoLogin";
import {
  describeDemoQuestionError,
  demoLogout,
  getDemoStatus,
  type DemoRepo,
} from "./lib/demo";
import {
  loadActiveRepo,
  resolveActiveRepo,
  saveActiveRepo,
  type StoredTurn,
} from "./lib/storage";
import {
  describeIngestPhase,
  ingestPhaseReducer,
  initialIngestState,
  isIngestRunning,
  mapIngestError,
} from "./lib/ingestPhase";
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
 * Turn raw backend / browser error text into friendly, actionable copy in the Kin voice.
 * Unknown messages are passed through with a friendly prefix so no detail is lost.
 */
function kinError(message: string): string {
  switch (message) {
    case "Audio payload is empty":
      return "Kin heard only silence. Hold the mic a little longer, then press it again to send.";
    case "Audio payload is not a valid WebM file":
      return "That recording was unreadable. Press the mic and ask again.";
    case "Transcription service unavailable":
      return "Kin could not make out your words. Try again in a moment.";
    case "Speech synthesis service unavailable":
      return "Kin has lost its voice. Try again in a moment.";
    case "Response contained unverifiable citations; no answer produced":
      return "Kin won't answer without proof. Try rephrasing your question.";
    case "The language model is rate-limited. Try again shortly.":
      return "Kin is rate-limited. Wait a minute, then ask again.";
    case "Transcription is rate-limited. Try again shortly.":
      return "Kin needs a short break before it can listen again. Wait a minute, then ask.";
    case "The language model is unavailable right now. Try again shortly.":
      return "Kin can't reach its language model right now. Try again in a moment.";
    case "The commit store is unavailable right now. Try again shortly.":
      return "The commit store is unavailable right now. Try again in a moment.";
    case "Several repositories are ingested. Choose one with repo_id.":
      return "Several repositories are on file. Ingest the one you want again to select it, then ask.";
    case "Unknown repository. Ingest it first or choose one from GET /repos.":
      return "Kin does not know that repository. Ingest it again, then ask.";
    case "Audio recording is too large":
      return "That recording is too long for Kin. Keep your question short and try again.";
    case "repo_path is required":
      return "Enter the repository's full path first.";
    case "Network and device paths are not allowed":
      return "Kin only reads local folders. Use a local path.";
    case "repo_path is outside the allowed repository roots":
      return "That folder is outside the repositories this server is allowed to read.";
    case "Failed to fetch":
    case "Network error.":
      return "Kin can't reach the backend. Check that the backend is running on port 8000, then try again.";
  }
  if (message.startsWith("repo_path must be an absolute path")) {
    return "Use the repository's full path, for example C:\\Users\\you\\code\\project.";
  }
  if (/permission|NotAllowed|denied/i.test(message)) {
    return "Kin can't hear you. Allow microphone access in your browser, then press the mic again.";
  }
  return `Kin hit a snag: ${message}`;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

type IngestOutcome =
  | { ok: true; result: IngestResult }
  | { ok: false; aborted: true }
  | { ok: false; aborted?: false; status: number; message: string };

async function postIngest(repoPath: string, signal?: AbortSignal): Promise<IngestOutcome> {
  try {
    const response = await fetch("/api/ingest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo_path: repoPath }),
      signal,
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
      return { ok: false, status: response.status, message: detail };
    }

    const result = (await response.json()) as IngestResult;
    return { ok: true, result };
  } catch (err) {
    if (signal?.aborted || (err instanceof Error && err.name === "AbortError")) {
      return { ok: false, aborted: true };
    }
    return {
      ok: false,
      status: 0,
      message: err instanceof Error ? err.message : "Network error.",
    };
  }
}

// ---------------------------------------------------------------------------
// Turn persistence helpers (text and metadata only, never audio)
// ---------------------------------------------------------------------------

function toStoredTurn(turn: VoiceTurn, repoId: string): StoredTurn {
  return {
    turnId: turn.turnId,
    repoId,
    question: turn.userText,
    answer: turn.ghostText,
    citations: turn.citations.map((c) => c.sha),
    timeline: turn.timeline,
    at: Date.now(),
    status: turn.status,
    timelineNote: turn.timelineNote,
    unknowns: turn.unknowns,
  };
}

function fromStoredTurn(stored: StoredTurn): VoiceTurn {
  const bySha = new Map(stored.timeline.map((t) => [t.sha, t]));
  const citations: CitedCommit[] = stored.citations.map((sha) => {
    const entry = bySha.get(sha);
    return {
      sha,
      short_sha: sha.slice(0, 7),
      message: entry?.subject,
      author: entry?.author,
      timestamp: entry?.timestamp,
    };
  });
  return {
    id: stored.turnId,
    turnId: stored.turnId,
    repoId: stored.repoId,
    userText: stored.question,
    ghostText: stored.answer,
    citations,
    status: stored.status ?? "answered",
    timeline: stored.timeline,
    timelineNote: stored.timelineNote ?? "",
    unknowns: stored.unknowns ?? [],
    // No audio is stored; replay fetches speech again through speak(text).
    audioState: "none",
  };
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

/**
 * The one repository view every part of the workspace renders from (Requirement 68).
 * "pending" while GET /repos validates a saved repository; then none, ingesting or connected.
 */
type RepoView = "pending" | "none" | "ingesting" | "connected";

function deriveRepoView(repo: RepoState, validating: boolean): RepoView {
  if (repo.kind === "ingesting") return "ingesting";
  if (repo.kind === "ingested") return "connected";
  if (repo.kind === "unknown" && validating) return "pending";
  return "none";
}

function RepoStatusPill({ repo, view }: { repo: RepoState; view: RepoView }) {
  let tone = "idle";
  let label: React.ReactNode = view === "pending" ? "Checking repository…" : "Awaiting repository";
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

function TopBar({ repo, view }: { repo: RepoState; view: RepoView }) {
  return (
    <header className="topbar" data-enter="0">
      <div className="topbar__inner">
        <div className="topbar__brand">
          <Logo variant="wordmark" size={24} className="topbar__logo" />
          <span className="topbar__tagline">Your codebase. Your companion.</span>
        </div>

        <div className="topbar__actions">
          <RepoStatusPill repo={repo} view={view} />
          <a
            className="kiro-badge"
            href="https://kiro.dev"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="kiro-badge__spark" aria-hidden="true" />
            Built with Kiro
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
  repo: RepoState;
  view: RepoView;
  onRepoChange: (repo: RepoState) => void;
}

function IngestPanel({ repo, view, onRepoChange }: IngestPanelProps) {
  // "Change repository" only reveals the form. It never deletes data or calls DELETE.
  const [changing, setChanging] = useState(false);
  const [repoPath, setRepoPath] = useState("");
  const [ingest, dispatch] = useReducer(ingestPhaseReducer, initialIngestState);
  const loading = isIngestRunning(ingest);
  const [feedback, setFeedback] = useState<{
    kind: "success" | "error";
    text: string;
    stats?: IngestResult;
  } | null>(null);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const detailsId = useId();

  // The in-flight request's controller, and the repo state to restore on cancel.
  const abortRef = useRef<AbortController | null>(null);
  const repoRef = useRef(repo);
  repoRef.current = repo;
  const previousRepoRef = useRef<RepoState>(repo);

  // Elapsed seconds: one interval while a request is in flight, always cleaned up.
  useEffect(() => {
    if (!loading) return;
    const id = window.setInterval(() => dispatch({ type: "tick" }), 1000);
    return () => window.clearInterval(id);
  }, [loading]);

  // Stop waiting if the panel unmounts mid-request.
  useEffect(() => () => abortRef.current?.abort(), []);

  const handleCancel = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const handleSubmit = useCallback(
    async (e: React.FormEvent) => {
      e.preventDefault();
      const path = repoPath.trim();
      if (!path || loading) return;

      const controller = new AbortController();
      abortRef.current = controller;
      previousRepoRef.current = repoRef.current;

      dispatch({ type: "submit" });
      setFeedback(null);
      setDetailsOpen(false);
      onRepoChange({ kind: "ingesting" });

      // /ingest is synchronous, so the client has no real progress to report.
      // "Validating path" is shown briefly while the request goes out, then "indexing".
      const pending = postIngest(path, controller.signal);
      const phaseTimer = window.setTimeout(() => dispatch({ type: "dispatched" }), 250);
      const res = await pending;
      window.clearTimeout(phaseTimer);
      if (abortRef.current === controller) abortRef.current = null;

      if (res.ok) {
        dispatch({ type: "succeeded", commits: res.result.ingested + res.result.skipped });
        const { ingested, skipped, errors } = res.result;
        const summary =
          `Kin read ${ingested} new commit${ingested !== 1 ? "s" : ""}, ` +
          `skipped ${skipped} already known` +
          (errors.length > 0 ? `, and ${errors.length} could not be read` : "") +
          ".";
        setFeedback({
          kind: "success",
          text: `${summary} Now ask Kin about this repository.`,
          stats: res.result,
        });
        setChanging(false);
        onRepoChange({
          kind: "ingested",
          name: res.result.repo_name ?? repoName(path),
          commits: res.result.commit_count ?? ingested + skipped,
          repoId: res.result.repo_id ?? null,
        });
      } else {
        if (res.aborted) {
          dispatch({ type: "cancelled" });
          onRepoChange(previousRepoRef.current);
        } else {
          const error = mapIngestError(res.status, res.message);
          dispatch({ type: "failed", error });
          setFeedback({ kind: "error", text: error.message });
          onRepoChange({ kind: "error" });
        }
      }
    },
    [repoPath, loading, onRepoChange],
  );

  const connected = view === "connected";
  const showForm = view === "none" || view === "ingesting" || (connected && changing);
  const stats = feedback?.stats;
  const summaryName = repo.kind === "ingested" ? (repo.name ?? stats?.repo_name ?? null) : null;
  const summaryCommits =
    repo.kind === "ingested"
      ? (repo.commits ?? (stats ? (stats.commit_count ?? stats.ingested + stats.skipped) : null))
      : null;
  const summaryLine =
    summaryName === null
      ? "Repository ingested"
      : summaryCommits === null
        ? summaryName
        : `${summaryName} · ${summaryCommits} commit${summaryCommits !== 1 ? "s" : ""}`;
  const heading =
    view === "none"
      ? "Step 1: Give Kin a repository"
      : view === "ingesting"
        ? "Indexing repository"
        : "Repository";

  return (
    <section className="card ingest-panel" aria-label="Ingest repository" data-enter="2">
      <div className="card__header">
        {view === "none" && (
          <span className="card__step" aria-hidden="true">01</span>
        )}
        <h2 className="ingest-panel__heading">{heading}</h2>
      </div>

      {view === "pending" && (
        <p className="ingest-panel__pending">Checking saved repository…</p>
      )}

      {connected && (
        <div className="ingest-panel__feedback ingest-panel__feedback--success ingest-panel__summary">
          <div className="ingest-summary">
            <span className="ingest-summary__line">{summaryLine}</span>
            <button
              type="button"
              className="ingest-summary__toggle"
              aria-expanded={detailsOpen}
              aria-controls={detailsId}
              onClick={() => setDetailsOpen((open) => !open)}
            >
              Details
            </button>
          </div>
          <div id={detailsId} className="ingest-details gk-scroll" hidden={!detailsOpen}>
            {stats ? (
              <dl className="ingest-stats">
                <div className="ingest-stats__item">
                  <dt>new</dt>
                  <dd>{stats.ingested}</dd>
                </div>
                <div className="ingest-stats__item">
                  <dt>known</dt>
                  <dd>{stats.skipped}</dd>
                </div>
                <div className="ingest-stats__item">
                  <dt>unreadable</dt>
                  <dd>{stats.errors.length}</dd>
                </div>
              </dl>
            ) : null}
            <p className="ingest-panel__feedback-text">
              {feedback?.kind === "success"
                ? feedback.text
                : "Restored from your last session. Ingest again to refresh the counts."}
            </p>
          </div>
          <button
            type="button"
            className="ingest-panel__change"
            aria-expanded={changing}
            onClick={() => setChanging((open) => !open)}
          >
            Change repository
          </button>
        </div>
      )}

      {showForm && (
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
            {loading ? "Reading commits…" : "Ingest"}
          </button>
        </div>
      </form>
      )}

      {/* Announces phase changes. Errors are announced by their own role="alert". */}
      <div className="sr-only" role="status" aria-live="polite" data-testid="ingest-live">
        {ingest.phase === "failed" ? "" : describeIngestPhase(ingest)}
      </div>

      {loading && (
        <div className="ingest-progress">
          <p className="ingest-progress__text">
            {describeIngestPhase(ingest)} <span className="ingest-progress__elapsed">{ingest.elapsed}s elapsed</span>
          </p>
          <p className="ingest-progress__note">
            Cancel only stops Kin from waiting. The server may finish indexing in the background.
          </p>
          <button type="button" className="ingest-progress__cancel" onClick={handleCancel}>
            Cancel
          </button>
        </div>
      )}

      {ingest.phase === "cancelled" && (
        <p className="ingest-panel__feedback ingest-panel__feedback--error ingest-panel__feedback-text">
          {describeIngestPhase(ingest)}
        </p>
      )}

      {feedback?.kind === "error" && (
        <div className="ingest-panel__feedback ingest-panel__feedback--error" role="alert">
          <p className="ingest-panel__feedback-text">{feedback.text}</p>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------

/** Hosted-demo session handed to the workspace after login (Requirement 106.3). */
interface DemoSession {
  repo: DemoRepo;
  /** The server rejected the session (401): go back to the login screen. */
  onUnauthorized: () => void;
  onSignOut: () => void;
}

const LOCAL_EDITION_URL = "https://github.com/Tuxhar01/gitkin#local-setup";

/** Replaces the ingest panel in the hosted demo: the repository is preloaded and cannot be changed. */
function DemoNote({ repo, onSignOut }: { repo: DemoRepo; onSignOut: () => void }) {
  const display = repo.source.includes("github.com/")
    ? repo.source.replace(/^.*github\.com\//, "").replace(/\.git$/, "").replace(/\/$/, "")
    : repo.name;
  return (
    <section className="card demo-note" aria-label="Demo repository" data-enter="2">
      <p style={{ margin: 0 }}>
        Preloaded demo repository: {display} (BSD-3-Clause) at <span className="repo-pill__mono">{repo.sha.slice(0, 7)}</span>.{" "}
        Full local ingestion is available in the{" "}
        <a href={LOCAL_EDITION_URL} target="_blank" rel="noopener noreferrer">
          open-source local edition
        </a>
        .
        <button type="button" className="demo-note__signout" onClick={onSignOut}>
          Sign out
        </button>
      </p>
    </section>
  );
}

const WAKE_POLL_MS = 5000;
const WAKE_MAX_POLLS = 24; // about 2 minutes

type Gate =
  | { kind: "checking" }
  | { kind: "local" }
  | { kind: "waking"; attempts: number; gaveUp: boolean }
  | { kind: "login"; notice: string | null }
  | { kind: "demo"; repo: DemoRepo };

/** Startup gate (Requirement 106.1): ask /api/demo/status once, then show the workspace, the login or the wake-up screen. */
export default function App() {
  const [gate, setGate] = useState<Gate>({ kind: "checking" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    getDemoStatus(ctrl.signal)
      .then((s) => {
        if (ctrl.signal.aborted) return;
        if (s.mode === "local") return setGate({ kind: "local" });
        if (s.mode === "demo" && s.ready && s.authenticated && s.repo) {
          return setGate({ kind: "demo", repo: s.repo });
        }
        if (s.mode === "demo" && s.ready && !s.authenticated) {
          return setGate({ kind: "login", notice: null });
        }
        // starting (502/503/504) or demo but not ready: poll every 5 s for about 2 minutes.
        setGate((prev) => {
          const attempts = prev.kind === "waking" ? prev.attempts + 1 : 1;
          return { kind: "waking", attempts, gaveUp: attempts >= WAKE_MAX_POLLS };
        });
      })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [attempt]);

  // Re-check while waking.
  const wakingGaveUp = gate.kind === "waking" ? gate.gaveUp : true;
  const waking = gate.kind === "waking";
  const wakeAttempts = gate.kind === "waking" ? gate.attempts : 0;
  useEffect(() => {
    if (!waking || wakingGaveUp) return;
    const id = window.setTimeout(() => setAttempt((n) => n + 1), WAKE_POLL_MS);
    return () => window.clearTimeout(id);
  }, [waking, wakingGaveUp, wakeAttempts]);

  const handleSignOut = useCallback(() => {
    void demoLogout().then(() => setGate({ kind: "login", notice: null }));
  }, []);
  const handleUnauthorized = useCallback(() => {
    setGate({ kind: "login", notice: "Your demo session ended. Enter the password to continue. Your saved conversations are kept." });
  }, []);

  if (gate.kind === "waking") {
    return (
      <main className="demo-gate" id="main">
        <section className="card demo-gate__card" aria-label="Demo starting">
          <Logo variant="wordmark" size={28} />
          <h1 className="demo-gate__title">{gate.gaveUp ? "The demo is not responding" : "Waking up the demo…"}</h1>
          <p className="demo-gate__text" role="status">
            {gate.gaveUp
              ? "It has not come up after about two minutes. Try again, or check back later."
              : "The free hosting instance sleeps when idle, so the first visit can take up to a minute or two. This page checks again every few seconds."}
          </p>
          {gate.gaveUp && (
            <button
              type="button"
              className="ingest-panel__button"
              onClick={() => {
                setGate({ kind: "waking", attempts: 0, gaveUp: false });
                setAttempt((n) => n + 1);
              }}
            >
              Try again
            </button>
          )}
        </section>
      </main>
    );
  }
  if (gate.kind === "login") {
    return <DemoLogin notice={gate.notice} onSuccess={() => setAttempt((n) => n + 1)} />;
  }
  if (gate.kind === "demo") {
    return (
      <Workspace
        key="demo"
        demo={{ repo: gate.repo, onUnauthorized: handleUnauthorized, onSignOut: handleSignOut }}
      />
    );
  }
  // "checking" renders the local workspace at once (baseline behaviour, no delay) under an opaque cover
  // that is removed when the status answers, so a hosted visitor never sees the ingest form.
  return (
    <>
      <Workspace key="local" />
      {gate.kind === "checking" && <div className="demo-boot" aria-hidden="true" />}
    </>
  );
}

function Workspace({ demo }: { demo?: DemoSession }) {
  // One-time workspace entrance: true only for the first moments of this mount.
  const entering = useEntranceOnce();
  const transcriptScrollRef = useScrollEdges();
  // AudioPlayer imperative handle.
  const audioPlayerRef = useRef<AudioPlayerHandle>(null);

  // useVoiceChat runs the round-trip and owns the conversation history.
  // What we know about the commit store, for the top-bar pill and request scoping.
  // In the hosted demo the repository is the preloaded one, selected as soon as the workspace mounts.
  const [repo, setRepo] = useState<RepoState>(() =>
    demo
      ? { kind: "ingested", name: demo.repo.name, commits: demo.repo.commit_count, repoId: demo.repo.repo_id }
      : { kind: "unknown" },
  );
  // True while a saved repository is being validated against GET /repos.
  const [validating, setValidating] = useState(() => demo === undefined && loadActiveRepo() !== null);
  const repoView = deriveRepoView(repo, validating);
  const activeRepoId = repo.kind === "ingested" ? repo.repoId : null;
  const commitCount = repo.kind === "ingested" ? repo.commits : null;

  // Repository-scoped conversation history (History_Store). It restores or starts the
  // active conversation whenever the repository changes.
  const history = useConversationHistory(activeRepoId, commitCount);
  const { append: appendToHistory } = history;
  const activeRepoRef = useRef<string | null>(activeRepoId);
  activeRepoRef.current = activeRepoId;
  const commitCountRef = useRef<number | null>(commitCount);
  commitCountRef.current = commitCount;
  const [saveNotice, setSaveNotice] = useState<string | null>(null);

  // A finished answer is stored in the conversation that was active when its request started.
  // Stale answers never get here (the hook drops them), and pending, partial and
  // not-ingested turns are never stored.
  const handleTurnComplete = useCallback(
    (turn: VoiceTurn, origin: TurnOrigin) => {
      if (origin.conversationId === null || origin.repoId === null) return;
      if (turn.repoId !== origin.repoId) return;
      if (turn.status === "not_ingested" || turn.ghostText.startsWith(NOT_INGESTED_PREFIX)) return;
      const revision = origin.repoId === activeRepoRef.current ? commitCountRef.current : null;
      const failure = appendToHistory(
        origin.repoId,
        origin.conversationId,
        toStoredTurn(turn, origin.repoId),
        revision,
      );
      setSaveNotice(failure !== null && failure !== "not_found" ? "Couldn't save this conversation locally." : null);
    },
    [appendToHistory],
  );

  const conversationId =
    history.active !== null && history.active.repoId === activeRepoId ? history.activeId : null;
  // Voice replies preference: read once from localStorage, saved on every change.
  const [voiceReplies, setVoiceReplies] = useState<boolean>(loadVoiceReplies);
  const {
    status,
    errorMessage,
    errorStatus,
    errorRetryAfterS,
    notice,
    turns,
    onBlobReady,
    askTyped,
    stop,
    replay,
    hydrate,
  } = useVoiceChat(audioPlayerRef, activeRepoId, {
      conversationId,
      onTurnComplete: handleTurnComplete,
      autoSpeak: voiceReplies,
    });
  const handleVoiceRepliesChange = useCallback(
    (next: boolean) => {
      setVoiceReplies(next);
      saveVoiceReplies(next);
      // Turning replies off while Kin is speaking stops the playback; the text stays.
      if (!next && status === "speaking") stop();
    },
    [status, stop],
  );

  // On load, restore the saved repository only if GET /repos still lists it.
  // A failure here is silent: the app behaves as if nothing was saved.
  useEffect(() => {
    if (demo) return; // hosted demo: the repository comes from /api/demo/status
    const ctrl = new AbortController();
    listRepos(ctrl.signal)
      .then((repos) => {
        const saved = loadActiveRepo();
        if (saved === null) return;
        const resolved = resolveActiveRepo(saved, repos.map((r) => r.repo_id));
        if (resolved === null) {
          saveActiveRepo(null);
          return;
        }
        const entry = repos.find((r) => r.repo_id === resolved);
        // Never override what the user did while the request was in flight.
        setRepo((prev) =>
          prev.kind === "unknown"
            ? {
                kind: "ingested",
                name: entry?.name ?? null,
                commits: entry?.commit_count ?? null,
                repoId: resolved,
              }
            : prev,
        );
      })
      .catch(() => undefined)
      .finally(() => {
        if (!ctrl.signal.aborted) setValidating(false);
      });
    return () => ctrl.abort();
  }, []);

  // Remember the selected repository (not in the hosted demo, which always preloads its own).
  useEffect(() => {
    if (activeRepoId !== null && !demo) saveActiveRepo(activeRepoId);
  }, [activeRepoId]);

  // Show the active conversation's stored turns. Layout effect so the previous repository's
  // or conversation's turns are never painted. Hydrating also aborts anything in flight and
  // stops playback, and it makes no inference or speech call. `restoredAt` remembers which
  // turns came from storage so they get the "Saved answer" marker.
  const [restoredAt, setRestoredAt] = useState<ReadonlyMap<string, number>>(() => new Map());
  const historyActiveId = history.activeId;
  useLayoutEffect(() => {
    const stored =
      activeRepoId !== null && historyActiveId !== null
        ? (getConversation(activeRepoId, historyActiveId)?.turns ?? [])
        : [];
    hydrate(stored.map(fromStoredTurn));
    setRestoredAt(new Map(stored.map((t) => [t.turnId, t.at])));
    setSaveNotice(null);
  }, [activeRepoId, historyActiveId, hydrate]);

  // History panel: a slide-over on desktop, a drawer below 900px.
  const [historyOpen, setHistoryOpen] = useState(false);
  const narrow = useNarrowViewport();
  useEffect(() => {
    setHistoryOpen(false);
  }, [activeRepoId]);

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
  const handlePlayerError = useCallback(() => {
    // An audio failure is not a question failure. useVoiceChat catches the rejected
    // play() and shows the concise audio notice; raw player text is never displayed.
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
  // Hosted demo: quota (429) and busy or not-ready (503) answers get their own wording, never the LLM one.
  const demoError =
    demo && errorMessage !== null ? describeDemoQuestionError(errorStatus, errorMessage, errorRetryAfterS) : null;
  const displayError = rawError ? (demoError ?? kinError(rawError)) : null;

  // Hosted demo: a 401 means the session ended. Go back to the login screen; saved conversations stay in localStorage.
  const onUnauthorized = demo?.onUnauthorized;
  useEffect(() => {
    if (onUnauthorized && errorStatus === 401) onUnauthorized();
  }, [errorStatus, errorMessage, onUnauthorized]);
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

  // Switching or starting a conversation first stops everything for the previous one:
  // abort in-flight requests, bump the generation (so late responses are dropped) and stop playback.
  const historyTriggerRef = useRef<HTMLButtonElement>(null);
  const handleSelectConversation = useCallback(
    (id: string) => {
      if (id === history.activeId) return;
      handleStop();
      setDrawer(null);
      history.select(id);
    },
    [history, handleStop],
  );
  const handleNewChat = useCallback(() => {
    handleStop();
    setDrawer(null);
    history.startNew();
  }, [history, handleStop]);
  const handleDeleteConversation = useCallback(
    (id: string) => {
      // Deleting only removes the saved conversation; the repository and its index stay.
      if (id === history.activeId) {
        handleStop();
        setDrawer(null);
      }
      history.remove(id);
    },
    [history, handleStop],
  );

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
  const restoredAtRef = useRef(restoredAt);
  restoredAtRef.current = restoredAt;
  useEffect(() => {
    if (latestTurnId === null) return;
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    // Restored turns jump into place; only a turn added in this session scrolls smoothly.
    const restored = restoredAtRef.current.has(latestTurnId);
    latestTurnRef.current?.scrollIntoView({
      behavior: reduceMotion || restored ? "auto" : "smooth",
      block: "end",
    });
  }, [latestTurnId]);

  // Only conversations with answers are listed. A fresh, empty chat is the current view, not a saved item.
  const savedConversations = history.conversations.filter((c) => c.turns.length > 0);
  // Conversation-level notice: the repository gained or lost commits since these answers were saved.
  const stored = history.active;
  const revisionChanged =
    stored !== null &&
    stored.repoId === activeRepoId &&
    restoredAt.size > 0 &&
    typeof stored.repoRevision === "number" &&
    commitCount !== null &&
    stored.repoRevision !== commitCount;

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
    <div className="app" data-entrance={entering ? "run" : "done"}>
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <TopBar repo={repo} view={repoView} />

      <main className="workspace" id="main" tabIndex={-1} data-repo-view={repoView}>
        <div
          className={`workspace__intro${repoView === "connected" ? " workspace__intro--compact" : ""}`}
          data-enter="1"
        >
          <h1 className="app__title">Ask Kin about your git history</h1>
          {repoView === "connected" ? (
            <p className="app__subtitle app__subtitle--compact">
              Ask by voice or text. Every answer cites the commits.
            </p>
          ) : (
            <p className="app__subtitle">
              Every repository remembers why it changed. Ingest a repo, then ask Kin and get answers that cite the commits.
            </p>
          )}
        </div>

        <div className="workspace__grid">
          <aside className="workspace__rail gk-scroll">
            {demo ? (
              <DemoNote repo={demo.repo} onSignOut={demo.onSignOut} />
            ) : (
              <IngestPanel repo={repo} view={repoView} onRepoChange={setRepo} />
            )}

            <section className="card voice-panel" aria-label="Voice chat" data-enter="3">
              <div className="card__header">
                {repoView === "none" && (
                  <span className="card__step" aria-hidden="true">02</span>
                )}
                <h2 className="voice-panel__heading">Voice companion</h2>
              </div>
              <div className="voice-panel__controls" data-status={displayStatus}>
                <MicRecorder
                  onRecordingComplete={handleBlobReady}
                  onError={handleMicError}
                  disabled={busy}
                  onRecordingChange={setIsRecording}
                  discardToken={discardToken}
                />
                <StatusIndicator
                  status={displayStatus}
                  message={displayError ?? notice ?? undefined}
                />
              </div>
              <VoiceRepliesToggle checked={voiceReplies} onChange={handleVoiceRepliesChange} />
            </section>
          </aside>

          <section
            className="card transcript"
            aria-label="Transcript"
            data-enter="4"
            data-conversation={
              turns.length === 0 ? "new" : busy ? "investigating" : restoredAt.size > 0 ? "restored" : "active"
            }
          >
            <div className="transcript__header">
              <h2 className="transcript__title">Transcript</h2>
              <div className="history-trigger">
                {activeRepoId !== null && (
                  <>
                    <button
                      ref={historyTriggerRef}
                      type="button"
                      className="history-trigger__btn"
                      aria-expanded={historyOpen}
                      onClick={() => setHistoryOpen((open) => !open)}
                    >
                      History
                    </button>
                    <button type="button" className="history-trigger__btn" onClick={handleNewChat}>
                      New chat
                    </button>
                  </>
                )}
                <span className="transcript__count">
                  {turns.length} turn{turns.length !== 1 ? "s" : ""}
                </span>
              </div>
            </div>

            {revisionChanged && (
              <p className="conversation-notice" role="note">
                Repository has changed since these answers.
              </p>
            )}
            {saveNotice !== null && (
              <p className="conversation-notice" role="status">
                {saveNotice}
              </p>
            )}

            <div
              ref={transcriptScrollRef}
              className="transcript__scroll gk-scroll gk-fade-y"
              data-testid="transcript-scroll"
            >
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
                        status={turn.status}
                        turnOrigin={restoredAt.has(turn.turnId) ? undefined : "new"}
                        actions={<CopyAnswerButton getText={() => formatAnswerForCopy(turn)} />}
                      >
                        {turn.timeline.length > 0 && (
                          <Timeline
                            entries={turn.timeline}
                            unknowns={turn.unknowns}
                            orderNote={turn.timelineNote}
                            onNodeClick={openDrawer}
                          />
                        )}
                        {restoredAt.has(turn.turnId) && (
                          <p className="saved-marker" data-testid="saved-marker">
                            Saved answer · {formatSavedDate(restoredAt.get(turn.turnId) ?? 0)}
                          </p>
                        )}
                      </ChatBubble>
                    );
                  })}
                </div>
              )}

              {turns.length === 0 && (
                <div className="transcript__empty" data-repo-view={repoView}>
                  <div className="transcript__mark" aria-hidden="true">
                    <Logo variant="mark" size={32} />
                  </div>
                  <p className="voice-panel__empty">
                    {repoView === "pending" &&
                      "Checking your saved repository…"}
                    {repoView === "none" &&
                      "Ask Kin about your repository's history. Ingest a repository in step 1, then press the microphone or type your question."}
                    {repoView === "ingesting" &&
                      "Kin is indexing your repository. You can ask as soon as it finishes."}
                    {repoView === "connected" &&
                      "Kin is ready. Ask by voice or text, or start with one of these."}
                  </p>
                  {repoView === "connected" && repo.kind === "ingested" && activeRepoId !== null && (
                    <StarterQuestions
                      disabled={busy}
                      onAsk={handleAskTyped}
                    />
                  )}
                </div>
              )}
            </div>

            {/* Composer: always visible below the conversation. Same handlers and labels as before. */}
            <div className="voice-panel__dock" data-testid="voice-dock">
              <TypedInput
                onSubmit={handleAskTyped}
                disabled={activeRepoId === null || busy || isRecording}
              />
              <button
                type="button"
                className="voice-panel__stop"
                onClick={handleStop}
                disabled={!canStop}
                aria-label="Stop Kin and cancel the current request"
              >
                Stop
              </button>
            </div>

            <HistoryPanel
              open={historyOpen && activeRepoId !== null}
              drawer={narrow}
              conversations={savedConversations}
              activeId={history.activeId}
              onSelect={handleSelectConversation}
              onNewChat={handleNewChat}
              onRename={history.rename}
              onDelete={handleDeleteConversation}
              onClose={() => setHistoryOpen(false)}
            />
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
