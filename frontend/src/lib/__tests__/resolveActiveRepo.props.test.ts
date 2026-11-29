// Feature: necrocommit, Property 14: repo selection resolution
// **Validates: Requirements 16.2, 16.3**

import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { resolveActiveRepo } from "../storage";

// Repo ids are non-empty strings; the empty string is treated as "no saved id".
const repoId = fc.string({ minLength: 1, maxLength: 24 });
const repoList = fc.array(repoId, { maxLength: 12 });
const saved = fc.option(repoId, { nil: undefined }).chain((v) =>
  fc.constantFrom(v, null as string | null | undefined, v),
);

describe("Property 14: repo selection resolution", () => {
  it("returns the saved id iff the list contains it, otherwise null", () => {
    fc.assert(
      fc.property(saved, repoList, (s, ids) => {
        const result = resolveActiveRepo(s, ids);
        if (typeof s === "string" && ids.includes(s)) expect(result).toBe(s);
        else expect(result).toBeNull();
      }),
      { numRuns: 200 },
    );
  });

  it("returns the saved id when it is guaranteed to be listed", () => {
    fc.assert(
      fc.property(repoList, repoId, repoList, (before, s, after) => {
        expect(resolveActiveRepo(s, [...before, s, ...after])).toBe(s);
      }),
      { numRuns: 200 },
    );
  });

  it("returns null for an empty list", () => {
    fc.assert(
      fc.property(saved, (s) => {
        expect(resolveActiveRepo(s, [])).toBeNull();
      }),
      { numRuns: 100 },
    );
  });
});
