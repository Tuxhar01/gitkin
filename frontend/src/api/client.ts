/**
 * Typed API client for the GitKin backend.
 *
 * All requests go through the `/api` prefix which Vite proxies to
 * http://localhost:8000 during development (see vite.config.ts).
 */

// ---------------------------------------------------------------------------
// Shared error type
// ---------------------------------------------------------------------------

/** Thrown for any non-2xx response. Contains the HTTP status and a human-readable message. */
export class ApiError extends Error {
  readonly status: number;
  /** Seconds from the Retry-After header or a `retry_after_s` body field, when the server sent one. */
  readonly retryAfterS: number | null;

  constructor(status: number, message: string, retryAfterS: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfterS = retryAfterS;
  }
}

/**
 * Parse a non-2xx response into an `ApiError`.
 * FastAPI surfaces error details as `{ "detail": string }` JSON; fall back to
 * the HTTP status text when the body is not parseable JSON.
 */
async function toApiError(response: Response): Promise<ApiError> {
  let message = `HTTP ${response.status}: ${response.statusText}`;
  const header = Number(response.headers?.get("Retry-After"));
  let retryAfterS: number | null = Number.isFinite(header) && header > 0 ? Math.ceil(header) : null;
  try {
    const body = await response.json();
    if (typeof body?.detail === "string" && body.detail.length > 0) {
      message = body.detail;
    }
    if (retryAfterS === null && typeof body?.retry_after_s === "number" && body.retry_after_s > 0) {
      retryAfterS = Math.ceil(body.retry_after_s);
    }
  } catch {
    // body was not JSON — keep the status-text message
  }
  return new ApiError(response.status, message, retryAfterS);
}

// ---------------------------------------------------------------------------
// Response types
// ---------------------------------------------------------------------------

/** Response from POST /audio/transcribe */
export interface TranscribeResponse {
  question: string;
}

// ---------------------------------------------------------------------------
// API functions
// ---------------------------------------------------------------------------

/**
 * POST /api/audio/transcribe
 *
 * Sends a WebM audio `Blob` recorded in the browser and returns the
 * transcribed question text.
 *
 * @throws {ApiError} on HTTP 4xx / 5xx responses
 */
export async function transcribeAudio(
  blob: Blob,
): Promise<TranscribeResponse> {
  const form = new FormData();
  form.append("file", blob, "recording.webm");

  const response = await fetch("/api/audio/transcribe", {
    method: "POST",
    body: form,
  });

  if (!response.ok) {
    throw await toApiError(response);
  }

  return response.json() as Promise<TranscribeResponse>;
}

/**
 * GET /api/tts/stream?text=<encoded>
 *
 * Requests synthesized speech for `text` and returns the raw
 * `ReadableStream<Uint8Array>` of `audio/mpeg` chunks.
 *
 * The caller is responsible for consuming the stream (e.g. piping it to
 * an `AudioContext` via `MediaSource`).
 *
 * @throws {ApiError}  on HTTP 4xx / 5xx responses (checked before the first
 *                     byte is consumed so a 502 never delivers partial audio).
 * @throws {TypeError} when the response body is null (should not happen in
 *                     a normal browser environment).
 */
export async function fetchTTSStream(
  text: string,
): Promise<ReadableStream<Uint8Array>> {
  const url = `/api/tts/stream?text=${encodeURIComponent(text)}`;

  const response = await fetch(url, { method: "GET" });

  if (!response.ok) {
    throw await toApiError(response);
  }

  if (!response.body) {
    throw new TypeError("TTS response body is null");
  }

  return response.body;
}

// ---------------------------------------------------------------------------
// Voice turn: POST /api/audio/transcribe
// ---------------------------------------------------------------------------

/** One validated commit cited by the ghost (decoded from the X-Citations header). */
export interface CitedCommit {
  sha: string;
  short_sha: string;
  message?: string;
  author?: string;
  timestamp?: string;
}

/** One commit in the chronological progression behind an answer (X-Timeline). Order is not causation. */
export interface TimelineEntry {
  order: number;
  sha: string;
  /** introduced | modified | fixed | replaced | removed | reverted (from the commit's own record) */
  stage: string;
  /** documented | inferred */
  basis: string;
  /** YYYY-MM-DD author date (X-Timeline header entries only; full records carry `timestamp`) */
  date?: string;
  // Present only in full timeline records (RAGAnswer.timeline / TurnRecord.timeline), not in X-Timeline.
  short_sha?: string;
  timestamp?: string;
  author?: string;
  subject?: string;
  files?: { path: string; status: string }[];
  stage_source?: string;
  claims?: { text: string; basis: string }[];
  quotes?: string[];
}

/** A complete voice turn: metadata from headers plus the streaming audio body. */
export interface VoiceTurnResponse {
  /** The transcribed question, or null if the header was absent. */
  transcript: string | null;
  /** The ghost's written answer (with [SHA:...] markers), or null if absent. */
  answer: string | null;
  /** Validated commits cited in the answer. */
  citations: CitedCommit[];
  /** answered | partial | unknown | not_ingested (X-Answer-Status), or null. */
  status: string | null;
  /** True when the server clipped any metadata header to fit size limits. */
  truncated: boolean;
  /** Cited commits in chronological order (empty when none). */
  timeline: TimelineEntry[];
  /** The audio/mpeg body. */
  audio: ReadableStream<Uint8Array>;
}

/** Decode a header value holding Base64 of UTF-8 text. Returns null when absent or malformed. */
export function decodeBase64Utf8(value: string | null): string | null {
  if (value === null) return null;
  try {
    const binary = atob(value);
    const bytes = Uint8Array.from(binary, (ch) => ch.charCodeAt(0));
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return null;
  }
}

function parseTimeline(value: string | null): TimelineEntry[] {
  const json = decodeBase64Utf8(value);
  if (!json) return [];
  try {
    const parsed: unknown = JSON.parse(json);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is TimelineEntry =>
        typeof item === "object" && item !== null && typeof (item as TimelineEntry).sha === "string",
    );
  } catch {
    return [];
  }
}

function parseCitations(value: string | null): CitedCommit[] {
  const json = decodeBase64Utf8(value);
  if (!json) return [];
  try {
    const parsed: unknown = JSON.parse(json);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is CitedCommit =>
        typeof item === "object" &&
        item !== null &&
        typeof (item as CitedCommit).sha === "string",
    );
  } catch {
    return [];
  }
}

/**
 * POST /api/audio/transcribe
 *
 * Sends a recorded WebM question. The backend answers with an audio/mpeg
 * stream plus X-Transcript, X-Answer and X-Citations metadata headers.
 *
 * @throws {ApiError} on HTTP 4xx / 5xx responses
 * @throws {DOMException} named "AbortError" when `signal` aborts the request
 */
export async function askByVoice(
  blob: Blob,
  signal?: AbortSignal,
  repoId?: string | null,
): Promise<VoiceTurnResponse> {
  const form = new FormData();
  form.append("file", blob, "recording.webm");
  // Scope the question to one ingested repository (optional when only one exists).
  if (repoId) form.append("repo_id", repoId);

  const response = await fetch("/api/audio/transcribe", {
    method: "POST",
    body: form,
    signal,
  });

  if (!response.ok) {
    throw await toApiError(response);
  }
  if (!response.body) {
    throw new TypeError("Server returned an empty audio response.");
  }

  return {
    transcript: decodeBase64Utf8(response.headers.get("X-Transcript")),
    answer: decodeBase64Utf8(response.headers.get("X-Answer")),
    citations: parseCitations(response.headers.get("X-Citations")),
    status: response.headers.get("X-Answer-Status"),
    truncated: response.headers.get("X-Metadata-Truncated") === "1",
    timeline: parseTimeline(response.headers.get("X-Timeline")),
    audio: response.body,
  };
}

// ---------------------------------------------------------------------------
// Phase 4: typed questions, speech, turns and commit forensics
// ---------------------------------------------------------------------------

/** One verified claim of an answer (rag/contract.py). */
export interface Claim {
  text: string;
  /** documented | inferred | unverified */
  basis: string;
  /** Full 40-character SHAs backing the claim. */
  commits: string[];
  quote?: string;
}

/**
 * Response from POST /api/rag/answer (backend `RAGResponse`).
 * `turn_id` can be passed to `getTurn` / `getCommit`.
 */
export interface RAGAnswer {
  text: string;
  cited_shas: string[];
  fallback: boolean;
  /** answered | partial | unknown | not_ingested */
  status: string;
  claims: Claim[];
  dropped: { text: string; reason: string; quote?: string }[];
  /** Full timeline records (superset of the X-Timeline header entries). */
  timeline: TimelineEntry[];
  timeline_note: string;
  unknowns: string[];
  history: boolean;
  evidence: Record<string, { excerpt: string; message: string; files: string[] }>;
  retrieved_shas: string[];
  turn_id: string;
  repo_id: string;
}

/** Stored evidence of one answered turn: GET /api/turns/{turn_id}. */
export interface TurnRecord {
  turn_id: string;
  repo_id: string | null;
  question: string;
  text: string;
  status: string;
  cited_shas: string[];
  retrieved_shas: string[];
  claims: Claim[];
  timeline: TimelineEntry[];
  timeline_note: string;
  unknowns: string[];
  evidence: Record<string, { excerpt: string; message: string; files: string[] }>;
  history: boolean;
}

export interface DiffLine {
  /** add | del | ctx */
  kind: "add" | "del" | "ctx";
  text: string;
  /** Set when the line carries a verified quote of the turn. */
  highlight?: boolean;
}

export interface DiffHunk {
  header: string;
  lines: DiffLine[];
}

export interface DiffFile {
  path: string;
  old_path: string | null;
  status: string;
  hunks: DiffHunk[];
  lines_total: number;
  truncated: boolean;
}

/** Evidence of one turn about one commit; null in `CommitDetail` when no turn matched. */
export interface EvidenceBlock {
  turn_id: string;
  cited: boolean;
  retrieved: boolean;
  claims: { text: string; basis: string | null; quote: string | null }[];
  excerpt: string | null;
}

/** GET /api/repos/{repo_id}/commits/{sha} */
export interface CommitDetail {
  sha: string;
  short_sha: string;
  author: string;
  timestamp: string;
  message: string;
  files: DiffFile[];
  highlighted_lines: number;
  truncated: boolean;
  evidence: EvidenceBlock | null;
}

async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, { method: "GET", signal });
  if (!response.ok) {
    throw await toApiError(response);
  }
  return response.json() as Promise<T>;
}

/**
 * POST /api/audio/stt
 *
 * Transcribes a recording without answering it.
 *
 * @throws {ApiError} on HTTP 4xx / 5xx responses
 */
export async function transcribeOnly(
  blob: Blob,
  signal?: AbortSignal,
): Promise<TranscribeResponse> {
  const form = new FormData();
  form.append("file", blob, "recording.webm");

  const response = await fetch("/api/audio/stt", {
    method: "POST",
    body: form,
    signal,
  });
  if (!response.ok) {
    throw await toApiError(response);
  }
  return response.json() as Promise<TranscribeResponse>;
}

/**
 * POST /api/rag/answer
 *
 * Answers a typed question. `repoId` may be null/undefined when only one
 * repository is ingested.
 *
 * @throws {ApiError} on HTTP 4xx / 5xx responses
 */
export async function askText(
  repoId: string | null | undefined,
  question: string,
  signal?: AbortSignal,
): Promise<RAGAnswer> {
  const response = await fetch("/api/rag/answer", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, repo_id: repoId ?? null }),
    signal,
  });
  if (!response.ok) {
    throw await toApiError(response);
  }
  return response.json() as Promise<RAGAnswer>;
}

/**
 * POST /api/tts/stream
 *
 * Synthesizes `text` and returns the `Response` whose body is an audio/mpeg
 * stream (so callers can read it as a stream or as a Blob).
 *
 * @throws {ApiError} on HTTP 4xx / 5xx responses
 */
export async function speak(
  text: string,
  signal?: AbortSignal,
): Promise<Response> {
  const response = await fetch("/api/tts/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
    signal,
  });
  if (!response.ok) {
    throw await toApiError(response);
  }
  return response;
}

/**
 * GET /api/turns/{turn_id}
 *
 * @throws {ApiError} 404 once the turn has expired
 */
export function getTurn(
  turnId: string,
  signal?: AbortSignal,
): Promise<TurnRecord> {
  return getJson<TurnRecord>(`/api/turns/${encodeURIComponent(turnId)}`, signal);
}

/**
 * GET /api/repos/{repo_id}/commits/{sha}?turn_id=
 *
 * @throws {ApiError} on HTTP 4xx / 5xx responses
 */
export function getCommit(
  repoId: string,
  sha: string,
  turnId?: string | null,
  signal?: AbortSignal,
): Promise<CommitDetail> {
  const query = turnId ? `?turn_id=${encodeURIComponent(turnId)}` : "";
  return getJson<CommitDetail>(
    `/api/repos/${encodeURIComponent(repoId)}/commits/${encodeURIComponent(sha)}${query}`,
    signal,
  );
}

/** One ingested repository, as returned by GET /api/repos. */
export interface RepoSummary {
  repo_id: string;
  name: string;
  path: string;
  commit_count: number;
}

/**
 * GET /api/repos
 *
 * Lists ingested repositories.
 *
 * @throws {ApiError} on HTTP 4xx / 5xx responses
 */
export async function listRepos(signal?: AbortSignal): Promise<RepoSummary[]> {
  const body = await getJson<{ repos?: unknown }>("/api/repos", signal);
  if (!Array.isArray(body?.repos)) return [];
  return body.repos.filter(
    (r): r is RepoSummary =>
      typeof r === "object" && r !== null && typeof (r as RepoSummary).repo_id === "string",
  );
}
