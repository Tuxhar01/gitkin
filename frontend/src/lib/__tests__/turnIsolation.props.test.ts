// Feature: necrocommit, Property 15: per-repo turn isolation and cap
// **Validates: Requirements 16.4, 16.5, 16.6**
import { beforeEach, describe, expect, it } from "vitest";
import fc from "fast-check";
import { MAX_TURNS, loadTurns, saveTurns, type StoredTurn } from "../storage";

const repoIdArb = fc.string({ minLength: 1, maxLength: 12 });

/** A turn for `repoId`; `idx` makes turnId unique within a sequence. */
function turnsFor(repoId: string, n: number, tag: string): StoredTurn[] {
  return Array.from({ length: n }, (_, i) => ({
    turnId: `${tag}-${i}`,
    repoId,
    question: `q ${tag} ${i}`,
    answer: `a ${tag} ${i}`,
    citations: [],
    timeline: [],
    at: i,
  }));
}

describe("Property 15: per-repo turn isolation and cap", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("isolates repos, keeps order, and keeps only the last 20 turns", () => {
    fc.assert(
      fc.property(
        fc.tuple(repoIdArb, repoIdArb).filter(([a, b]) => a !== b),
        fc.integer({ min: 0, max: 45 }),
        fc.integer({ min: 0, max: 45 }),
        ([repoA, repoB], nA, nB) => {
          window.sessionStorage.clear();
          const turnsA = turnsFor(repoA, nA, "A");
          const turnsB = turnsFor(repoB, nB, "B");
          saveTurns(repoA, turnsA);
          saveTurns(repoB, turnsB);

          const loadedA = loadTurns(repoA);
          const loadedB = loadTurns(repoB);

          // Isolation: only own turns come back.
          expect(loadedA.every((t) => t.repoId === repoA && t.turnId.startsWith("A-"))).toBe(true);
          expect(loadedB.every((t) => t.repoId === repoB && t.turnId.startsWith("B-"))).toBe(true);

          // Cap and recency: exactly the last MAX_TURNS, in order.
          expect(loadedA.length).toBeLessThanOrEqual(MAX_TURNS);
          expect(loadedB.length).toBeLessThanOrEqual(MAX_TURNS);
          expect(loadedA).toEqual(turnsA.slice(-MAX_TURNS));
          expect(loadedB).toEqual(turnsB.slice(-MAX_TURNS));
        },
      ),
      { numRuns: 100 },
    );
  });

  it("ignores turns of another repo passed to saveTurns", () => {
    fc.assert(
      fc.property(
        fc.tuple(repoIdArb, repoIdArb).filter(([a, b]) => a !== b),
        fc.integer({ min: 0, max: 30 }),
        fc.integer({ min: 0, max: 30 }),
        ([repoA, repoB], nA, nB) => {
          window.sessionStorage.clear();
          const mixed = [...turnsFor(repoA, nA, "A"), ...turnsFor(repoB, nB, "B")];
          saveTurns(repoA, mixed);

          expect(loadTurns(repoA)).toEqual(turnsFor(repoA, nA, "A").slice(-MAX_TURNS));
          expect(loadTurns(repoB)).toEqual([]);
        },
      ),
      { numRuns: 100 },
    );
  });
});
