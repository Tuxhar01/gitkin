// Feature: necrocommit, Properties 40-46: History_Store (tasks 83.1 - 83.7)
// **Validates: Requirements 78.1, 78.3, 78.4, 78.5, 78.6, 78.7, 78.9, 78.25**

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fc from "fast-check";
import {
  appendTurn,
  createConversation,
  DEFAULT_TITLE,
  generateTitle,
  getActiveConversationId,
  HISTORY_KEY,
  listConversations,
  loadIndex,
  MAX_CONVERSATIONS,
  MAX_TURNS_PER_CONVERSATION,
  migrateLegacyTurns,
  TITLE_MAX_CHARS,
  type Conversation,
} from "../history";
import { saveTurns } from "../storage";
import { makeTurn, repoIdArb, turnArb } from "./historyArb";

const RUNS = { numRuns: 100 };

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe("Property 40: Conversation bound enforcement", () => {
  it("keeps at most 30 per repo and evicts the least recently updated", () => {
    fc.assert(
      fc.property(repoIdArb, fc.integer({ min: 1, max: 45 }), (repoId, n) => {
        window.localStorage.clear();
        const ids: string[] = [];
        for (let i = 0; i < n; i++) {
          const r = createConversation(repoId);
          expect(r.ok).toBe(true);
          ids.push((r.value as Conversation).id);
        }
        const kept = listConversations(repoId).map((c) => c.id);
        expect(kept.length).toBe(Math.min(n, MAX_CONVERSATIONS));
        expect(new Set(kept)).toEqual(new Set(ids.slice(-MAX_CONVERSATIONS)));
      }),
      RUNS,
    );
  });
});

describe("Property 41: Turn bound enforcement", () => {
  it("keeps at most 50 turns, dropping the oldest first", () => {
    fc.assert(
      fc.property(repoIdArb, fc.integer({ min: 1, max: 70 }), (repoId, n) => {
        window.localStorage.clear();
        const conv = createConversation(repoId).value as Conversation;
        for (let i = 0; i < n; i++) {
          expect(appendTurn(repoId, conv.id, makeTurn(repoId, i)).ok).toBe(true);
        }
        const turns = listConversations(repoId)[0].turns.map((t) => t.turnId);
        const expected = Array.from({ length: n }, (_, i) => `t-${i}`).slice(-MAX_TURNS_PER_CONVERSATION);
        expect(turns).toEqual(expected);
      }),
      RUNS,
    );
  });
});

describe("Property 42: Per-repository isolation", () => {
  it("never shows one repo's conversations under another, even with the same display name", () => {
    fc.assert(
      fc.property(
        fc.tuple(repoIdArb, repoIdArb).filter(([a, b]) => a !== b),
        fc.string({ minLength: 1, maxLength: 20 }), // shared display name
        fc.integer({ min: 1, max: 4 }),
        fc.integer({ min: 1, max: 4 }),
        ([a, b], displayName, na, nb) => {
          window.localStorage.clear();
          const idsA: string[] = [];
          const idsB: string[] = [];
          for (let i = 0; i < na; i++) {
            const c = createConversation(a).value as Conversation;
            idsA.push(c.id);
            appendTurn(a, c.id, makeTurn(a, i, displayName));
          }
          for (let i = 0; i < nb; i++) {
            const c = createConversation(b).value as Conversation;
            idsB.push(c.id);
            appendTurn(b, c.id, makeTurn(b, i, displayName));
          }
          expect(new Set(listConversations(a).map((c) => c.id))).toEqual(new Set(idsA));
          expect(new Set(listConversations(b).map((c) => c.id))).toEqual(new Set(idsB));
          // A turn tagged with the other repo is refused.
          const r = appendTurn(a, idsA[0], makeTurn(b, 99));
          expect(r.ok).toBe(false);
          expect(listConversations(b).every((c) => c.repoId === b)).toBe(true);
        },
      ),
      RUNS,
    );
  });
});

describe("Property 43: Malformed data is discarded without data loss to valid records", () => {
  const validConv = (repoId: string) =>
    fc
      .record({
        id: fc.uuid(),
        title: fc.string({ maxLength: 30 }),
        createdAt: fc.integer({ min: 0, max: 4e12 }),
        updatedAt: fc.integer({ min: 0, max: 4e12 }),
        turns: fc.array(turnArb(repoId), { maxLength: 3 }),
        repoRevision: fc.integer({ min: 0, max: 1000 }),
      })
      .map((c) => ({ ...c, repoId }));

  const corrupt = (c: Conversation): fc.Arbitrary<unknown> =>
    fc.constantFrom<unknown>(
      { ...c, title: 5 },
      { ...c, repoId: "other-repo" },
      { ...c, turns: "nope" },
      { ...c, turns: [...c.turns, { question: 1 }] },
      { ...c, createdAt: "x" },
      { ...c, id: undefined },
      null,
      42,
      "text",
    );

  it("keeps every valid record unchanged and drops every invalid one, without throwing", () => {
    fc.assert(
      fc.property(
        repoIdArb,
        fc.array(validConv("R"), { minLength: 0, maxLength: 5 }),
        fc.array(validConv("R"), { minLength: 0, maxLength: 5 }),
        fc.integer({ min: 0, max: 3 }),
        (repoId, goodRaw, toCorrupt, pick) => {
          const good = goodRaw.map((c) => ({ ...c, repoId, turns: c.turns.map((t) => ({ ...t, repoId })) }));
          const goodIds = new Set(good.map((c) => c.id));
          const bad: unknown[] = [];
          for (const c of toCorrupt) {
            if (goodIds.has(c.id)) continue;
            const base = { ...c, repoId, turns: c.turns.map((t) => ({ ...t, repoId })) } as Conversation;
            bad.push(fc.sample(corrupt(base), pick + 1)[pick]);
          }
          window.localStorage.setItem(
            HISTORY_KEY,
            JSON.stringify({
              version: 1,
              repos: { [repoId]: { conversations: [...bad, ...good], activeConversationId: null, migrated: false } },
            }),
          );
          let loaded: Conversation[] = [];
          expect(() => {
            loaded = loadIndex().repos[repoId]?.conversations ?? [];
          }).not.toThrow();
          expect(loaded).toEqual(good);
        },
      ),
      RUNS,
    );
  });

  it("treats corrupt JSON, a wrong version and a wrong shape as empty", () => {
    for (const raw of ["{not json", JSON.stringify({ version: 2, repos: {} }), JSON.stringify([1, 2]), "null"]) {
      window.localStorage.setItem(HISTORY_KEY, raw);
      expect(loadIndex()).toEqual({ version: 1, repos: {} });
    }
  });
});

describe("Property 44: Quota failure degrades without throwing", () => {
  function install(failures: number): { calls: () => number } {
    const real = Storage.prototype.setItem;
    let n = 0;
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, k: string, v: string) {
      n += 1;
      if (n <= failures) throw new DOMException("full", "QuotaExceededError");
      return real.call(this, k, v);
    });
    return { calls: () => n };
  }

  it("evicts the least recently updated conversation across repos and retries once", () => {
    fc.assert(
      fc.property(repoIdArb, repoIdArb, fc.integer({ min: 1, max: 4 }), (a, b, n) => {
        vi.restoreAllMocks();
        window.localStorage.clear();
        const oldest = createConversation(a).value as Conversation; // least recently updated overall
        for (let i = 0; i < n; i++) createConversation(b);
        const spy = install(1);
        let result: ReturnType<typeof createConversation> | undefined;
        expect(() => {
          result = createConversation(b);
        }).not.toThrow();
        expect(spy.calls()).toBe(2);
        expect(result?.ok).toBe(true);
        expect(listConversations(a).some((c) => c.id === oldest.id)).toBe(false);
        expect(listConversations(b).some((c) => c.id === result?.value?.id)).toBe(true);
        vi.restoreAllMocks();
      }),
      RUNS,
    );
  });

  it("returns a typed failure after exactly two attempts and never throws", () => {
    fc.assert(
      fc.property(repoIdArb, fc.integer({ min: 0, max: 3 }), (repoId, n) => {
        vi.restoreAllMocks();
        window.localStorage.clear();
        const conv = createConversation(repoId).value as Conversation;
        for (let i = 0; i < n; i++) createConversation(repoId);
        const spy = install(2);
        let result: ReturnType<typeof appendTurn> | undefined;
        expect(() => {
          result = appendTurn(repoId, conv.id, makeTurn(repoId, 1));
        }).not.toThrow();
        expect(spy.calls()).toBe(2);
        expect(result?.ok).toBe(false);
        expect(result?.reason).toBe("quota");
        vi.restoreAllMocks();
      }),
      RUNS,
    );
  });

  it("reports an unavailable storage as a typed failure", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const r = createConversation("r1");
    expect(r.ok).toBe(false);
    expect(r.reason).toBe("unavailable");
  });
});

describe("Property 45: Title generation is deterministic and bounded", () => {
  it("is deterministic, collapses whitespace, caps at 60 chars plus an ellipsis, and falls back", () => {
    fc.assert(
      fc.property(fc.string({ maxLength: 200 }), (q) => {
        const t = generateTitle(q);
        expect(generateTitle(q)).toBe(t);
        expect(t.trim()).toBe(t);
        expect(t).not.toMatch(/\s{2,}|[\t\n\r]/);
        expect(Array.from(t).length).toBeLessThanOrEqual(TITLE_MAX_CHARS + 1);
        if (t.endsWith("\u2026")) {
          expect(Array.from(t).length).toBeGreaterThan(1);
        } else if (t !== DEFAULT_TITLE) {
          expect(q.replace(/\s+/g, " ")).toContain(t);
        }
        if (q.trim() === "") expect(t).toBe(DEFAULT_TITLE);
      }),
      RUNS,
    );
  });

  it("falls back for missing input and strips leading punctuation", () => {
    expect(generateTitle(undefined)).toBe(DEFAULT_TITLE);
    expect(generateTitle(null)).toBe(DEFAULT_TITLE);
    expect(generateTitle("  ...?? ")).toBe(DEFAULT_TITLE);
    expect(generateTitle("  >> why   did\n auth  change? ")).toBe("why did auth change?");
    const long = "word ".repeat(30);
    const t = generateTitle(long);
    expect(t.endsWith("\u2026")).toBe(true);
    expect(t).toBe(`${"word ".repeat(12).trimEnd()}\u2026`);
  });
});

describe("Property 46: Legacy turn migration is a lossless, idempotent round trip", () => {
  it("migrates the legacy turns into one active conversation, once", () => {
    fc.assert(
      fc.property(
        repoIdArb.chain((id) =>
          fc.array(turnArb(id), { minLength: 1, maxLength: 20 }).map((turns) => ({ id, turns })),
        ),
        ({ id, turns }) => {
          window.localStorage.clear();
          window.sessionStorage.clear();
          saveTurns(id, turns);

          const first = migrateLegacyTurns(id);
          expect(first).not.toBeNull();
          expect(first?.turns).toEqual(turns);
          expect(first?.title).toBe(generateTitle(turns[0].question));
          expect(getActiveConversationId(id)).toBe(first?.id);

          const writes = vi.spyOn(Storage.prototype, "setItem");
          expect(migrateLegacyTurns(id)).toBeNull();
          expect(writes).not.toHaveBeenCalled();
          writes.mockRestore();

          const list = listConversations(id);
          expect(list).toHaveLength(1);
          expect(list[0].turns).toEqual(turns);
        },
      ),
      RUNS,
    );
  });

  it("does nothing when there are no legacy turns", () => {
    expect(migrateLegacyTurns("empty")).toBeNull();
    expect(listConversations("empty")).toEqual([]);
  });
});
