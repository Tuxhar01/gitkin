import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { Page } from "@playwright/test";
import type { CommitDetail, RAGAnswer, RepoSummary, TimelineEntry, TurnRecord } from "../../src/api/client";

const here = dirname(fileURLToPath(import.meta.url));
const KIN_MP3 = readFileSync(join(here, "..", "fixtures", "kin.mp3"));

export const SHAS = [
  "3f9a1c2e7b4d8a60c15e9f2b7d3a4c81e0b6f592",
  "7c1d4e8a2b9f3056d8e1a4c7b2f09e3d5a6c8b14",
  "b82e5f0a1c3d6974e2a8b5c1d0f47a93e6b2c8d5",
  "d4a7c9e1f3b50286a9c4e7d1b3f8052c6e9a1b47",
  "e91b3d5f7a2c4608b1d3f5a7c9e20486d1b3f5a9",
] as const;

export const REPO: RepoSummary = {
  repo_id: "demo-1a2b3c4d",
  name: "orbit-scheduler",
  path: "C:\\code\\orbit-scheduler",
  commit_count: 148,
};

export const QUESTION = "Why did the retry logic change over time?";

const TIMELINE: TimelineEntry[] = [
  { order: 1, sha: SHAS[0], stage: "introduced", basis: "documented", date: "2023-02-14", timestamp: "2023-02-14T09:12:00Z", author: "Ada Lovelace", subject: "Add fixed-interval retry to job runner", short_sha: SHAS[0].slice(0, 7) },
  { order: 2, sha: SHAS[1], stage: "modified", basis: "documented", date: "2023-04-02", timestamp: "2023-04-02T15:40:00Z", author: "Grace Hopper", subject: "Make retry count configurable", short_sha: SHAS[1].slice(0, 7) },
  { order: 3, sha: SHAS[2], stage: "fixed", basis: "documented", date: "2023-06-19", timestamp: "2023-06-19T11:05:00Z", author: "Ada Lovelace", subject: "Fix retry storm when the queue is saturated", short_sha: SHAS[2].slice(0, 7) },
  { order: 4, sha: SHAS[3], stage: "replaced", basis: "inferred", date: "2023-09-27", timestamp: "2023-09-27T08:30:00Z", author: "Linus Torvalds", subject: "Replace fixed interval with exponential backoff", short_sha: SHAS[3].slice(0, 7) },
  { order: 5, sha: SHAS[4], stage: "modified", basis: "inferred", date: "2023-11-08", timestamp: "2023-11-08T17:22:00Z", author: "Grace Hopper", subject: "Add jitter to backoff delays", short_sha: SHAS[4].slice(0, 7) },
];

export const ANSWER: RAGAnswer = {
  text:
    `The retry logic started as a fixed-interval loop [SHA:${SHAS[0]}], then gained a configurable retry count [SHA:${SHAS[1]}]. ` +
    `A retry storm under a saturated queue was fixed [SHA:${SHAS[2]}], and the interval was later replaced by exponential backoff [SHA:${SHAS[3]}] with jitter added afterwards [SHA:${SHAS[4]}].`,
  cited_shas: [...SHAS],
  fallback: false,
  status: "answered",
  claims: [
    { text: "Retries began as a fixed-interval loop.", basis: "documented", commits: [SHAS[0]], quote: "Add fixed-interval retry to job runner" },
    { text: "The retry count became configurable.", basis: "documented", commits: [SHAS[1]], quote: "Make retry count configurable" },
    { text: "A retry storm on a saturated queue was fixed.", basis: "documented", commits: [SHAS[2]], quote: "Fix retry storm when the queue is saturated" },
    { text: "Backoff replaced the fixed interval.", basis: "inferred", commits: [SHAS[3]], quote: "Replace fixed interval with exponential backoff" },
    { text: "Jitter was added to the delays.", basis: "inferred", commits: [SHAS[4]], quote: "Add jitter to backoff delays" },
  ],
  dropped: [],
  timeline: TIMELINE,
  timeline_note: "Commits are listed in date order. Order does not imply that one change caused another.",
  unknowns: ["Why the maximum delay was capped at 60 seconds is not recorded in these commits."],
  history: true,
  evidence: Object.fromEntries(
    TIMELINE.map((t) => [t.sha, { excerpt: t.subject ?? "", message: t.subject ?? "", files: ["scheduler/retry.py"] }]),
  ),
  retrieved_shas: [...SHAS],
  turn_id: "turn-demo-0001",
  repo_id: REPO.repo_id,
};

export const COMMIT: CommitDetail = {
  sha: SHAS[3],
  short_sha: SHAS[3].slice(0, 7),
  author: "Linus Torvalds",
  timestamp: "2023-09-27T08:30:00Z",
  message: "Replace fixed interval with exponential backoff\n\nA fixed delay kept hammering a struggling worker pool. Double the delay on every attempt, up to a cap.",
  files: [
    {
      path: "scheduler/retry.py",
      old_path: null,
      status: "modified",
      lines_total: 9,
      truncated: false,
      hunks: [
        {
          header: "@@ -12,7 +12,10 @@ def run_with_retry(job):",
          lines: [
            { kind: "ctx", text: "    attempt = 0" },
            { kind: "ctx", text: "    while attempt < job.max_retries:" },
            { kind: "del", text: "        time.sleep(RETRY_INTERVAL)" },
            { kind: "add", text: "        delay = min(BASE_DELAY * 2 ** attempt, MAX_DELAY)", highlight: true },
            { kind: "add", text: "        time.sleep(delay)", highlight: true },
            { kind: "ctx", text: "        attempt += 1" },
          ],
        },
      ],
    },
  ],
  highlighted_lines: 2,
  truncated: false,
  evidence: {
    turn_id: ANSWER.turn_id,
    cited: true,
    retrieved: true,
    claims: [{ text: "Backoff replaced the fixed interval.", basis: "inferred", quote: "Replace fixed interval with exponential backoff" }],
    excerpt: "Replace fixed interval with exponential backoff. A fixed delay kept hammering a struggling worker pool.",
  },
};

const TURN_RECORD: TurnRecord = {
  turn_id: ANSWER.turn_id,
  repo_id: REPO.repo_id,
  question: QUESTION,
  text: ANSWER.text,
  status: ANSWER.status,
  cited_shas: ANSWER.cited_shas,
  retrieved_shas: ANSWER.retrieved_shas,
  claims: ANSWER.claims,
  timeline: ANSWER.timeline,
  timeline_note: ANSWER.timeline_note,
  unknowns: ANSWER.unknowns,
  evidence: ANSWER.evidence,
  history: ANSWER.history,
};

export interface MockOptions {
  /** Repositories returned by GET /api/repos. */
  repos: RepoSummary[];
  /** Delay before POST /api/ingest answers, ms. */
  ingestDelayMs?: number;
  /** POST /api/tts/stream returns 502 instead of audio. */
  ttsFails?: boolean;
}

/** Record of every /api request, for assertions. */
export interface ApiCall { method: string; path: string }

/** Mock every /api/* route. Nothing reaches a backend or an LLM. */
export async function mockApi(page: Page, opts: MockOptions): Promise<ApiCall[]> {
  const calls: ApiCall[] = [];
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });

  // Only the app's own /api/* paths; Vite serves /src/api/client.ts too.
  await page.route(/^https?:\/\/[^/]+\/api\//, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();
    calls.push({ method, path });

    if (method === "GET" && path === "/api/repos") return route.fulfill(json({ repos: opts.repos }));
    if (method === "POST" && path === "/api/ingest") {
      await new Promise((r) => setTimeout(r, opts.ingestDelayMs ?? 0));
      return route.fulfill(
        json({ ingested: 148, skipped: 0, errors: [], repo_id: REPO.repo_id, repo_name: REPO.name, commit_count: REPO.commit_count }),
      );
    }
    if (method === "POST" && path === "/api/rag/answer") return route.fulfill(json(ANSWER));
    if (method === "POST" && path === "/api/audio/stt") return route.fulfill(json({ question: QUESTION }));
    if (method === "POST" && path === "/api/audio/transcribe") return route.fulfill(json({ detail: "not mocked" }, 404));
    if (method === "GET" && /^\/api\/turns\/[^/]+$/.test(path)) return route.fulfill(json(TURN_RECORD));
    if (method === "GET" && /^\/api\/repos\/[^/]+\/commits\/[^/]+$/.test(path)) {
      const sha = decodeURIComponent(path.split("/").pop() ?? COMMIT.sha);
      return route.fulfill(json({ ...COMMIT, sha, short_sha: sha.slice(0, 7) }));
    }
    if (method === "POST" && path === "/api/tts/stream") {
      if (opts.ttsFails) return route.fulfill(json({ detail: "Speech synthesis service unavailable" }, 502));
      return route.fulfill({ status: 200, contentType: "audio/mpeg", body: KIN_MP3 });
    }
    return route.fulfill(json({ detail: `unmocked ${method} ${path}` }, 404));
  });
  return calls;
}

/** Seed storage before the app loads (runs on every navigation of this page). */
export async function seedStorage(
  page: Page,
  seed: { activeRepo?: string; turns?: { repoId: string; turns: unknown[] } },
): Promise<void> {
  await page.addInitScript((s) => {
    if (s.activeRepo) window.localStorage.setItem("gitkin.activeRepo", s.activeRepo);
    if (s.turns) window.sessionStorage.setItem(`gitkin.turns.${s.turns.repoId}`, JSON.stringify(s.turns.turns));
  }, seed);
}

/** Make screenshots deterministic: no animation, transition or caret. */
export async function freezeMotion(page: Page): Promise<void> {
  await page.addStyleTag({
    content:
      "*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important;scroll-behavior:auto!important}",
  });
}
