/**
 * answerFormat.ts
 *
 * Pure helpers for one finished answer: the Copy Answer plain text (Requirement 80.2) and the
 * Evidence_Summary count (80.4). No I/O, no clipboard access, no API calls.
 *
 * Only data a turn already holds is used: the answer text, the verified citations, the timeline
 * (subject, date, stage, documented or inferred basis), the timeline note and the unknowns.
 */

export interface CopyCitation {
  sha: string;
  short_sha?: string;
  message?: string;
}

export interface CopyTimelineEntry {
  sha: string;
  short_sha?: string;
  subject?: string;
  date?: string;
  stage?: string;
  basis?: string;
}

export interface CopyTurn {
  ghostText: string;
  citations: readonly CopyCitation[];
  timeline?: readonly CopyTimelineEntry[];
  timelineNote?: string;
  unknowns?: readonly string[];
}

const SHA_MARKER_RE = /\[SHA:([0-9a-f]{40})\]/g;
/** Any marker-like leftover, so malformed text never leaks a raw "[SHA:" into the copy. */
const LEFTOVER_MARKER_RE = /\[SHA:\s*([0-9a-fA-F]*)\s*\]?/g;

const shortOf = (sha: string, short?: string): string => (short && short.length > 0 ? short : sha.slice(0, 7));

/** Replace `[SHA:<40 hex>]` markers with the short SHA in parentheses. */
export function replaceShaMarkers(text: string): string {
  return text
    .replace(SHA_MARKER_RE, (_m, sha: string) => `(${sha.slice(0, 7)})`)
    .replace(LEFTOVER_MARKER_RE, (_m, partial: string) => (partial ? `(${partial.slice(0, 7)})` : ""));
}

/** Unique citation SHAs, in first-seen order. */
export function uniqueShas(shas: readonly string[]): string[] {
  return [...new Set(shas)];
}

/** Number of distinct verified citations behind an answer. */
export function countUniqueCitations(citations: readonly { sha: string }[]): number {
  return new Set(citations.map((c) => c.sha)).size;
}

/** Statuses that are refusals: no evidence summary is shown for them. */
const REFUSAL_STATUSES = new Set(["unknown", "not_ingested"]);

/**
 * The Evidence_Summary label ("1 commit cited", "3 commits cited"), or null when it should
 * stay hidden (no citations, or a refusal). It never carries a confidence score.
 */
export function evidenceSummary(
  citations: readonly { sha: string }[],
  status?: string,
): string | null {
  if (status !== undefined && REFUSAL_STATUSES.has(status)) return null;
  const n = countUniqueCitations(citations);
  if (n === 0) return null;
  return `${n} commit${n === 1 ? "" : "s"} cited`;
}

/** Plain-text version of one answer for the clipboard. */
export function formatAnswerForCopy(turn: CopyTurn): string {
  const timeline = turn.timeline ?? [];
  const bySha = new Map(timeline.map((t) => [t.sha, t]));
  const lines: string[] = [replaceShaMarkers(turn.ghostText).trim()];

  // Cited commits: the verified citations, then any timeline commit not already listed.
  const seen = new Set<string>();
  const commitLines: string[] = [];
  const addCommit = (sha: string, short: string | undefined, subject: string | undefined) => {
    if (seen.has(sha)) return;
    seen.add(sha);
    const entry = bySha.get(sha);
    const title = (subject ?? entry?.subject ?? "").trim();
    const basis = entry?.basis ? ` [${entry.basis}]` : "";
    const date = entry?.date ? ` ${entry.date}` : "";
    commitLines.push(`- ${shortOf(sha, short ?? entry?.short_sha)}${title ? ` ${title}` : ""}${date}${basis}`);
  };
  for (const c of turn.citations) addCommit(c.sha, c.short_sha, c.message?.split("\n")[0]);
  for (const t of timeline) addCommit(t.sha, t.short_sha, t.subject);
  if (commitLines.length > 0) lines.push("", "Cited commits:", ...commitLines);

  const note = turn.timelineNote?.trim() ?? "";
  if (note) lines.push("", replaceShaMarkers(note));

  const unknowns = (turn.unknowns ?? []).map((u) => u.trim()).filter((u) => u.length > 0);
  if (unknowns.length > 0) lines.push("", "Unknowns:", ...unknowns.map((u) => `- ${replaceShaMarkers(u)}`));

  return lines.join("\n");
}
