// Shared generators for the History_Store tests (not a test file).
import fc from "fast-check";
import type { StoredTurn } from "../storage";

const text = fc.string({ maxLength: 30 });
const sha = fc.stringMatching(/^[0-9a-f]{40}$/);

export const repoIdArb = fc.stringMatching(/^[a-z0-9]{1,12}$/);

export function turnArb(repoId: string, turnId?: string): fc.Arbitrary<StoredTurn> {
  return fc.record(
    {
      turnId: turnId !== undefined ? fc.constant(turnId) : fc.uuid(),
      repoId: fc.constant(repoId),
      question: text,
      answer: text,
      citations: fc.array(sha, { maxLength: 3 }),
      timeline: fc.array(
        fc.record({
          order: fc.integer({ min: 0, max: 50 }),
          sha,
          stage: fc.constantFrom("introduced", "modified", "fixed"),
          basis: fc.constantFrom("documented", "inferred"),
        }),
        { maxLength: 3 },
      ),
      at: fc.integer({ min: 1, max: 4_000_000_000_000 }),
      status: text,
      timelineNote: text,
      unknowns: fc.array(text, { maxLength: 2 }),
    },
    { requiredKeys: ["turnId", "repoId", "question", "answer", "citations", "timeline", "at"] },
  ) as fc.Arbitrary<StoredTurn>;
}

export function makeTurn(repoId: string, n: number, question = `question ${n}`): StoredTurn {
  return {
    turnId: `t-${n}`,
    repoId,
    question,
    answer: `answer ${n}`,
    citations: [],
    timeline: [],
    at: 1_000 + n,
  };
}
