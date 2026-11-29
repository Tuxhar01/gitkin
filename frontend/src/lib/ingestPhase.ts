/**
 * ingestPhase.ts
 *
 * Pure state for the ingestion panel: a phase reducer and `mapIngestError`.
 *
 * `/ingest` is synchronous, so the client cannot know real progress. Phases
 * describe what the client is doing (validating, indexing, done) and the
 * elapsed seconds; there is no percentage.
 *
 * Requirements: 17.1 - 17.7
 */

export type IngestPhaseName =
  | "idle"
  | "validating"
  | "indexing"
  | "done"
  | "failed"
  | "cancelled";

export type IngestErrorCategory =
  | "invalid_path"
  | "not_git_repo"
  | "path_not_allowed"
  | "upstream_error";

export interface MappedIngestError {
  category: IngestErrorCategory;
  message: string;
}

export interface IngestPhaseState {
  phase: IngestPhaseName;
  /** Whole seconds since the request was submitted. */
  elapsed: number;
  /** Commits known after a successful ingest (ingested + skipped). */
  commits: number | null;
  error: MappedIngestError | null;
}

export type IngestPhaseAction =
  | { type: "submit" }
  | { type: "dispatched" }
  | { type: "tick" }
  | { type: "succeeded"; commits: number }
  | { type: "failed"; error: MappedIngestError }
  | { type: "cancelled" }
  | { type: "reset" };

export const initialIngestState: IngestPhaseState = {
  phase: "idle",
  elapsed: 0,
  commits: null,
  error: null,
};

/** True while a request is in flight. */
export function isIngestRunning(state: IngestPhaseState): boolean {
  return state.phase === "validating" || state.phase === "indexing";
}

export function ingestPhaseReducer(
  state: IngestPhaseState,
  action: IngestPhaseAction,
): IngestPhaseState {
  switch (action.type) {
    case "submit":
      return { phase: "validating", elapsed: 0, commits: null, error: null };
    case "dispatched":
      return state.phase === "validating" ? { ...state, phase: "indexing" } : state;
    case "tick":
      return isIngestRunning(state) ? { ...state, elapsed: state.elapsed + 1 } : state;
    case "succeeded":
      return isIngestRunning(state)
        ? { ...state, phase: "done", commits: action.commits, error: null }
        : state;
    case "failed":
      return isIngestRunning(state) ? { ...state, phase: "failed", error: action.error } : state;
    case "cancelled":
      return isIngestRunning(state) ? { ...state, phase: "cancelled" } : state;
    case "reset":
      return initialIngestState;
    default:
      return state;
  }
}

/** Human-readable phase text, used on screen and in the live region. */
export function describeIngestPhase(state: IngestPhaseState): string {
  switch (state.phase) {
    case "validating":
      return "Validating path…";
    case "indexing":
      return "Indexing commits… Time depends on repository size.";
    case "done": {
      const n = state.commits ?? 0;
      return `Done. ${n} commit${n !== 1 ? "s" : ""} indexed.`;
    }
    case "failed":
      return state.error?.message ?? "Ingest failed.";
    case "cancelled":
      return "Cancelled. Kin stopped waiting, but the server may still finish indexing in the background.";
    default:
      return "";
  }
}

const MESSAGES: Record<IngestErrorCategory, string> = {
  invalid_path:
    "That path is not usable. Enter the repository's full local path, for example C:\\Users\\you\\code\\project.",
  not_git_repo:
    "That folder is not a Git repository. Choose the folder that contains the .git directory.",
  path_not_allowed:
    "That folder is outside the locations this server may read. Choose a folder under REPO_ALLOWED_ROOTS or ask the server owner to change that setting.",
  upstream_error:
    "Kin could not finish indexing because the server or its commit store had a problem. Check that the backend is running on port 8000, then try again.",
};

/**
 * Map an HTTP status and backend `detail` string to one of four categories.
 * Total: any input (including NaN, undefined or non-string values at runtime)
 * returns exactly one category with a non-empty message. Status 0 stands for a
 * network failure. Aborts are not errors; the caller maps them to "cancelled".
 */
export function mapIngestError(status: number, detail: string): MappedIngestError {
  const text = typeof detail === "string" ? detail : "";
  const code = typeof status === "number" && Number.isFinite(status) ? status : 0;

  let category: IngestErrorCategory = "upstream_error";
  if (code === 403 || /REPO_ALLOWED_ROOTS|outside the allowed repository roots/i.test(text)) {
    category = "path_not_allowed";
  } else if (code >= 500 || code === 0) {
    category = "upstream_error";
  } else if (/not a valid git repository|git repository/i.test(text) && !/^repo_path must be/i.test(text)) {
    category = "not_git_repo";
  } else if (
    code === 400 &&
    /repo_path|not a valid|does not exist|absolute path|network and device/i.test(text)
  ) {
    category = "invalid_path";
  } else if (code === 400 && text.trim() === "") {
    category = "invalid_path";
  }

  return { category, message: MESSAGES[category] };
}
