/**
 * Typed API client for the NecroCommit backend.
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

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/**
 * Parse a non-2xx response into an `ApiError`.
 * FastAPI surfaces error details as `{ "detail": string }` JSON; fall back to
 * the HTTP status text when the body is not parseable JSON.
 */
async function toApiError(response: Response): Promise<ApiError> {
  let message = `HTTP ${response.status}: ${response.statusText}`;
  try {
    const body = await response.json();
    if (typeof body?.detail === "string" && body.detail.length > 0) {
      message = body.detail;
    }
  } catch {
    // body was not JSON — keep the status-text message
  }
  return new ApiError(response.status, message);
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
  /** YYYY-MM-DD author date */
  date: string;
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