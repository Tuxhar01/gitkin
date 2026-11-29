import type { TimelineEntry } from "../api/client";
import "./Timeline.css";

export interface TimelineProps {
  /** Commits in chronological order, rendered as received. */
  entries: TimelineEntry[];
  unknowns?: string[];
  orderNote?: string;
  onNodeClick?: (sha: string) => void;
}

const KNOWN_STAGES = [
  "introduced",
  "modified",
  "fixed",
  "replaced",
  "removed",
  "reverted",
];

function stageClass(stage: string): string {
  return KNOWN_STAGES.includes(stage)
    ? `timeline__stage--${stage}`
    : "timeline__stage--other";
}

function displayDate(entry: TimelineEntry): string | null {
  const raw = entry.date ?? entry.timestamp;
  if (!raw) return null;
  // Both forms start with YYYY-MM-DD; keep the day only.
  return /^\d{4}-\d{2}-\d{2}/.test(raw) ? raw.slice(0, 10) : raw;
}

/** Compact chronological list of the commits behind an answer. */
export default function Timeline({
  entries,
  unknowns,
  orderNote,
  onNodeClick,
}: TimelineProps) {
  if (!entries || entries.length === 0) return null;

  const unknownItems = (unknowns ?? []).filter((u) => u.trim().length > 0);
  const note = orderNote?.trim() ?? "";

  return (
    <section className="timeline" aria-label="Commit timeline">
      <ol className="timeline__list">
        {entries.map((entry, i) => {
          const shortSha = entry.short_sha ?? entry.sha.slice(0, 7);
          const date = displayDate(entry);
          return (
            <li className="timeline__item" key={`${entry.sha}-${i}`}>
              <button
                type="button"
                className="timeline__node"
                aria-label={`Open commit ${shortSha} (${entry.stage}, ${entry.basis})`}
                onClick={() => onNodeClick?.(entry.sha)}
              >
                <span className="timeline__meta">
                  <span className="timeline__sha">{shortSha}</span>
                  {date && <span className="timeline__date">{date}</span>}
                </span>
                {entry.subject && (
                  <span className="timeline__subject">{entry.subject}</span>
                )}
                <span className="timeline__badges">
                  <span className={`timeline__stage ${stageClass(entry.stage)}`}>
                    {entry.stage}
                  </span>
                  <span
                    className={`timeline__basis timeline__basis--${
                      entry.basis === "documented" ? "documented" : "inferred"
                    }`}
                  >
                    {entry.basis}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>

      {note && <p className="timeline__note">{note}</p>}

      {unknownItems.length > 0 && (
        <div className="timeline__unknowns">
          <span className="timeline__unknowns-title">Unknowns</span>
          <ul>
            {unknownItems.map((u, i) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
