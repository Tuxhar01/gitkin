// Feature: necrocommit, Property 17: corrupt storage is discarded
// **Validates: Requirements 16.7, 16.8**
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fc from "fast-check";
import {
  ACTIVE_REPO_KEY,
  TURNS_KEY_PREFIX,
  loadActiveRepo,
  loadTurns,
  saveActiveRepo,
  saveTurns,
  type StoredTurn,
} from "../storage";

const RUNS = { numRuns: 100 };

const repoIdArb = fc.stringMatching(/^[a-z0-9]{1,12}$/);

const validTurn = (repoId: string, n = 0): StoredTurn => ({
  turnId: `t${n}`,
  repoId,
  question: "q",
  answer: "a",
  citations: [],
  timeline: [],
  at: 1,
});

/** Strings that are not a valid serialized turn list for any repo. */
const corruptRawArb = fc.oneof(
  fc.string(),
  fc.string().map((s) => "{" + s), // invalid JSON
  fc.constantFrom("null", "42", "true", '"x"', "{}", '{"a":1}', "[1,2]", "[null]", "[{}]", "", "[", "undefined"),
  fc.jsonValue().map((v) => JSON.stringify(v)).filter((s) => !s.startsWith("[]")),
);

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Property 17: corrupt storage is discarded", () => {
  it("loadTurns never throws, returns only valid turns, and removes corrupt data", () => {
    fc.assert(
      fc.property(repoIdArb, corruptRawArb, (repoId, raw) => {
        sessionStorage.clear();
        const key = TURNS_KEY_PREFIX + repoId;
        sessionStorage.setItem(key, raw);
        let result: StoredTurn[] = [];
        expect(() => {
          result = loadTurns(repoId);
        }).not.toThrow();
        expect(Array.isArray(result)).toBe(true);
        for (const t of result) expect(t.repoId).toBe(repoId);
        if (result.length === 0) {
          // Either the raw string was an empty list, or it was discarded.
          const left = sessionStorage.getItem(key);
          expect(left === null || JSON.parse(left).length === 0).toBe(true);
        }
      }),
      RUNS,
    );
  });

  it("discards a list containing a turn with the wrong repoId", () => {
    fc.assert(
      fc.property(repoIdArb, repoIdArb, (repoId, other) => {
        fc.pre(repoId !== other);
        sessionStorage.clear();
        const key = TURNS_KEY_PREFIX + repoId;
        sessionStorage.setItem(key, JSON.stringify([validTurn(repoId, 1), validTurn(other, 2)]));
        expect(loadTurns(repoId)).toEqual([]);
        expect(sessionStorage.getItem(key)).toBeNull();
      }),
      RUNS,
    );
  });

  it("round-trips valid turns", () => {
    fc.assert(
      fc.property(repoIdArb, fc.integer({ min: 0, max: 5 }), (repoId, n) => {
        sessionStorage.clear();
        const turns = Array.from({ length: n }, (_, i) => validTurn(repoId, i));
        saveTurns(repoId, turns);
        expect(loadTurns(repoId)).toEqual(turns);
      }),
      RUNS,
    );
  });

  it("loadActiveRepo returns null or a string and never throws for any stored value", () => {
    fc.assert(
      fc.property(fc.string(), (raw) => {
        localStorage.setItem(ACTIVE_REPO_KEY, raw);
        let result: string | null = "x";
        expect(() => {
          result = loadActiveRepo();
        }).not.toThrow();
        expect(result === null || typeof result === "string").toBe(true);
      }),
      RUNS,
    );
  });

  it("does not crash when storage throws (private mode)", () => {
    fc.assert(
      fc.property(repoIdArb, fc.string(), (repoId, id) => {
        const spies = [
          vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
            throw new Error("blocked");
          }),
          vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
            throw new Error("blocked");
          }),
          vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
            throw new Error("blocked");
          }),
        ];
        try {
          expect(loadActiveRepo()).toBeNull();
          expect(loadTurns(repoId)).toEqual([]);
          expect(() => saveActiveRepo(id)).not.toThrow();
          expect(() => saveTurns(repoId, [validTurn(repoId)])).not.toThrow();
        } finally {
          spies.forEach((s) => s.mockRestore());
        }
      }),
      RUNS,
    );
  });

  it("storage that only throws on setItem still loads", () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    try {
      expect(() => saveTurns("r1", [validTurn("r1")])).not.toThrow();
      expect(() => saveActiveRepo("r1")).not.toThrow();
      expect(loadTurns("r1")).toEqual([]);
      expect(loadActiveRepo()).toBeNull();
    } finally {
      spy.mockRestore();
    }
  });
});
