import { useCallback, useEffect, useId, useRef, useState } from "react";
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
  const idBase = useId();
  const listRef = useRef<HTMLOListElement>(null);
  const [fade, setFade] = useState<{ start: boolean; end: boolean }>({ start: false, end: false });

  const updateFade = useCallback(() => {
    const el = listRef.current;
    if (!el) return;
    const start = el.scrollLeft > 4;
    const end = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    setFade((prev) => (prev.start === start && prev.end === end ? prev : { start, end }));
  }, []);

  useEffect(() => {
    updateFade();
    const el = listRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(updateFade);
    observer.observe(el);
    return () => observer.disconnect();
  }, [updateFade, entries]);

  if (!entries || entries.length === 0) return null;

  const unknownItems = (unknowns ?? []).filter((u) => u.trim().length > 0);
  const note = orderNote?.trim() ?? "";

  return (
    <section className="timeline" aria-label="Commit timeline">
      <ol
        className="timeline__list gk-scroll"
        ref={listRef}
        tabIndex={0}
        aria-label="Cited commits, scroll sideways for more"
        data-fade-start={fade.start}
        data-fade-end={fade.end}
        onScroll={updateFade}
      >
        {entries.map((entry, i) => {
          const shortSha = entry.short_sha ?? entry.sha.slice(0, 7);
          const date = displayDate(entry);
          // The visible card text stays aria-hidden (no duplicate reading in browse mode). The
          // overlay button keeps its name and is described by the subject and date instead.
          const describedBy = [
            entry.subject ? `${idBase}-${i}-subject` : null,
            date ? `${idBase}-${i}-date` : null,
          ]
            .filter(Boolean)
            .join(" ");
          return (
            <li className="timeline__item" key={`${entry.sha}-${i}`}>
              {/*
                The node is a card; the button is an empty overlay that carries the accessible
                name. Keeping the visible text outside the button satisfies WCAG 2.5.3 (label in
                name) without changing the aria-label that tests and users rely on.
              */}
              <div className="timeline__node">
                <span className="timeline__meta" aria-hidden="true">
                  <span className="timeline__sha">{shortSha}</span>
                  {date && (
                    <span className="timeline__date" id={`${idBase}-${i}-date`}>
                      {date}
                    </span>
                  )}
                </span>
                {entry.subject && (
                  <span
                    className="timeline__subject"
                    id={`${idBase}-${i}-subject`}
                    title={entry.subject}
                    aria-hidden="true"
                  >
                    {entry.subject}
                  </span>
                )}
                <span className="timeline__badges" aria-hidden="true">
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
                <button
                  type="button"
                  className="timeline__hit"
                  aria-label={`Open commit ${shortSha} (${entry.stage}, ${entry.basis})`}
                  aria-describedby={describedBy || undefined}
                  onClick={() => onNodeClick?.(entry.sha)}
                />
              </div>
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
