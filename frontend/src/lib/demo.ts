/**
 * Hosted-demo helpers (Phase 17). Local mode never calls anything here except getDemoStatus, and a 404
 * or a network error from it means local mode. The password is sent once and never stored.
 */

export interface DemoRepo {
  repo_id: string;
  name: string;
  commit_count: number;
  source: string;
  sha: string;
}

export type DemoStatus =
  | { mode: "local" }
  /** The service answered 502/503/504: it is waking up or restarting. */
  | { mode: "starting" }
  | { mode: "demo"; ready: boolean; authenticated: boolean; repo: DemoRepo | null };

function asRepo(value: unknown): DemoRepo | null {
  if (typeof value !== "object" || value === null) return null;
  const r = value as Record<string, unknown>;
  if (typeof r.repo_id !== "string" || r.repo_id === "") return null;
  return {
    repo_id: r.repo_id,
    name: typeof r.name === "string" ? r.name : "itsdangerous",
    commit_count: typeof r.commit_count === "number" ? r.commit_count : 0,
    source: typeof r.source === "string" ? r.source : "",
    sha: typeof r.sha === "string" ? r.sha : "",
  };
}

/** GET /api/demo/status. Anything that is not a demo-mode answer is local mode. */
export async function getDemoStatus(signal?: AbortSignal): Promise<DemoStatus> {
  try {
    const response = await fetch("/api/demo/status", { method: "GET", signal, credentials: "same-origin" });
    if ([502, 503, 504].includes(response.status)) return { mode: "starting" };
    if (!response.ok) return { mode: "local" };
    const body = (await response.json()) as Record<string, unknown>;
    if (body?.demo !== true) return { mode: "local" };
    return {
      mode: "demo",
      ready: body.ready === true,
      authenticated: body.authenticated === true,
      repo: asRepo(body.repo),
    };
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") throw err;
    return { mode: "local" };
  }
}

export type LoginOutcome =
  | { ok: true }
  | { ok: false; status: number; message: string; retryAfterS: number | null };

/** POST /api/demo/login. The browser adds the same-origin Origin header itself. */
export async function demoLogin(password: string): Promise<LoginOutcome> {
  try {
    const response = await fetch("/api/demo/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
      credentials: "same-origin",
    });
    if (response.ok) return { ok: true };
    let message = "";
    let retryAfterS: number | null = null;
    const header = Number(response.headers.get("Retry-After"));
    if (Number.isFinite(header) && header > 0) retryAfterS = Math.ceil(header);
    try {
      const body = (await response.json()) as Record<string, unknown>;
      if (typeof body?.detail === "string") message = body.detail;
      if (retryAfterS === null && typeof body?.retry_after_s === "number" && body.retry_after_s > 0) {
        retryAfterS = Math.ceil(body.retry_after_s);
      }
    } catch {
      // not JSON
    }
    return { ok: false, status: response.status, message, retryAfterS };
  } catch {
    return { ok: false, status: 0, message: "", retryAfterS: null };
  }
}

/** POST /api/demo/logout. Failures are ignored: the screen goes back to the login either way. */
export async function demoLogout(): Promise<void> {
  try {
    await fetch("/api/demo/logout", { method: "POST", credentials: "same-origin" });
  } catch {
    // ignore
  }
}

/** "45 seconds", "3 minutes". */
export function formatWait(seconds: number): string {
  if (seconds < 90) return `${Math.max(1, Math.ceil(seconds))} second${Math.ceil(seconds) === 1 ? "" : "s"}`;
  const minutes = Math.ceil(seconds / 60);
  if (minutes < 120) return `${minutes} minutes`;
  return `${Math.ceil(minutes / 60)} hours`;
}

/** Login failure copy. A 429 shows the lockout and its retry time. */
export function describeLoginFailure(outcome: Extract<LoginOutcome, { ok: false }>): string {
  switch (outcome.status) {
    case 401:
      return "That password is not right. Check the testing instructions and try again.";
    case 429:
      return outcome.retryAfterS !== null
        ? `Too many attempts. Login is locked for now. Try again in ${formatWait(outcome.retryAfterS)}.`
        : "Too many attempts. Login is locked for now. Try again in a few minutes.";
    case 503:
    case 502:
    case 504:
      return "The demo is not ready yet. Wait a moment and try again.";
    case 403:
      return "The demo refused this request. Open the demo from its own web address and try again.";
    default:
      return "Kin can't reach the demo right now. Check your connection and try again.";
  }
}

/**
 * Hosted-demo copy for 429 and 503 answers to a question. Returns null when the status is not
 * one of those, so the existing error mapping applies. The server's own sentence is kept for
 * quota messages because it names the limit that was hit.
 */
export function describeDemoQuestionError(status: number | null, message: string, retryAfterS: number | null): string | null {
  const when = retryAfterS !== null ? ` Try again in ${formatWait(retryAfterS)}.` : "";
  if (status === null && (message === "Failed to fetch" || message === "Network error.")) {
    return "Kin can't reach the demo right now. Check your connection, then try again.";
  }
  if (status === 429) {
    // Provider throttling carries its own wording in the existing map, so leave that one alone.
    if (/language model|transcription is rate-limited/i.test(message)) return null;
    const base = /^(the )?demo/i.test(message) ? message.replace(/[.\s]+$/, "") : "Demo limit reached";
    return /try again in/i.test(base) ? `${base}.` : `${base}.${when}`;
  }
  if (status === 503) {
    if (/not ready/i.test(message)) return `The demo is not ready yet.${when || " Try again in a moment."}`;
    if (/busy/i.test(message)) return `Kin is busy with other questions.${when || " Try again in a few seconds."}`;
    return null;
  }
  return null;
}
