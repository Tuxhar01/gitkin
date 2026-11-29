// Feature: necrocommit, Property 16: turn storage round trip
// **Validates: Requirements 16.4, 16.8**

import { beforeEach, describe, expect, it } from "vitest";
import fc from "fast-check";
import { loadTurns, saveTurns, TURNS_KEY_PREFIX, type StoredTurn } from "../storage";

const text = fc.string({ maxLength: 40 });

const timelineEntry = fc.record(
  {
    order: fc.integer({ min: 0, max: 1000 }),
    sha: fc.stringMatching(/^[0-9a-f]{40}$/),
    stage: fc.constantFrom("introduced", "modified", "fixed", "replaced", "removed", "reverted"),
    basis: fc.constantFrom("documented", "inferred"),
    date: text,
    subject: text,
    quotes: fc.array(text, { maxLength: 3 }),
  },
  { requiredKeys: ["order", "sha", "stage", "basis"] },
);

function storedTurns(id: string) {
  return fc.array(
    fc.record(
      {
        turnId: text,
        repoId: fc.constant(id),
        question: text,
        answer: text,
        citations: fc.array(fc.stringMatching(/^[0-9a-f]{40}$/), { maxLength: 5 }),
        timeline: fc.array(timelineEntry, { maxLength: 5 }),
        at: fc.integer({ min: 0, max: 4_000_000_000_000 }),
        status: text,
        timelineNote: text,
        unknowns: fc.array(text, { maxLength: 3 }),
      },
      { requiredKeys: ["turnId", "repoId", "question", "answer", "citations", "timeline", "at"] },
    ),
    { maxLength: 20 },
  ) as fc.Arbitrary<StoredTurn[]>;
}

const FORBIDDEN_KEY = /audio|blob|objecturl|object_url|^url$|blob:/i;

function collectKeys(value: unknown, out: string[] = []): string[] {
  if (Array.isArray(value)) value.forEach((v) => collectKeys(v, out));
  else if (typeof value === "object" && value !== null) {
    for (const [k, v] of Object.entries(value)) {
      out.push(k);
      collectKeys(v, out);
    }
  }
  return out;
}

describe("Property 16: turn storage round trip", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("loadTurns returns what saveTurns stored, with no audio/Blob/object-URL data", () => {
    fc.assert(
      fc.property(
        fc.string({ minLength: 1, maxLength: 20 }).chain((id) =>
          storedTurns(id).map((turns) => ({ id, turns })),
        ),
        ({ id, turns }) => {
          window.sessionStorage.clear();
          saveTurns(id, turns);

          expect(loadTurns(id)).toEqual(turns);

          const raw = window.sessionStorage.getItem(`${TURNS_KEY_PREFIX}${id}`);
          expect(raw).not.toBeNull();
          const keys = collectKeys(JSON.parse(raw as string));
          expect(keys.filter((k) => FORBIDDEN_KEY.test(k))).toEqual([]);
          // Generated text never contains "blob:", so any occurrence would be an object URL.
          expect(raw as string).not.toMatch(/blob:/);
        },
      ),
      { numRuns: 150 },
    );
  });
});
