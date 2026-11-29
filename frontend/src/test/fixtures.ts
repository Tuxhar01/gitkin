import type { CommitDetail, RAGAnswer, TimelineEntry } from "../api/client";

export const SHA_A = "a".repeat(40);
export const SHA_B = "b".repeat(40);

export function makeTimeline(): TimelineEntry[] {
  return [
    { order: 1, sha: SHA_A, stage: "introduced", basis: "documented", date: "2021-03-04", subject: "Add lock" },
    { order: 2, sha: SHA_B, stage: "fixed", basis: "inferred", date: "2021-05-06", subject: "Fix lock race" },
  ];
}

export function makeAnswer(overrides: Partial<RAGAnswer> = {}): RAGAnswer {
  return {
    text: `I added the lock. [SHA:${SHA_A}]`,
    cited_shas: [SHA_A],
    fallback: false,
    status: "answered",
    claims: [],
    dropped: [],
    timeline: makeTimeline(),
    timeline_note: "Order is not causation.",
    unknowns: ["Why the timeout is 30s"],
    history: true,
    evidence: { [SHA_A]: { excerpt: "lock excerpt", message: "Add lock", files: ["a.py"] } },
    retrieved_shas: [SHA_A],
    turn_id: "turn-1",
    repo_id: "r1",
    ...overrides,
  };
}

export function makeCommit(overrides: Partial<CommitDetail> = {}): CommitDetail {
  return {
    sha: SHA_A,
    short_sha: SHA_A.slice(0, 7),
    author: "Ada",
    timestamp: "2021-03-04T10:00:00Z",
    message: "Add lock\n\nFull message body",
    files: [
      {
        path: "src/a.py",
        old_path: null,
        status: "modified",
        lines_total: 3,
        truncated: false,
        hunks: [
          {
            header: "@@ -1,2 +1,3 @@",
            lines: [
              { kind: "ctx", text: "unchanged line" },
              { kind: "add", text: "<img src=x onerror=alert(1)>", highlight: true },
              { kind: "del", text: "old line" },
            ],
          },
        ],
      },
    ],
    highlighted_lines: 1,
    truncated: false,
    evidence: {
      turn_id: "turn-1",
      cited: true,
      retrieved: true,
      claims: [{ text: "Added a lock", basis: "documented", quote: "the lock quote" }],
      excerpt: "EVIDENCE-EXCERPT",
    },
    ...overrides,
  };
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
