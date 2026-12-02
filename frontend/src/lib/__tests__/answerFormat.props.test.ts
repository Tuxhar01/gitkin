// Feature: necrocommit, Property 49: Copy Answer text contains every evidence element
// Feature: necrocommit, Property 50: Evidence summary count matches unique verified citations
// **Validates: Requirements 80.2, 80.4**
import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { countUniqueCitations, evidenceSummary, formatAnswerForCopy } from "../answerFormat";

const RUNS = { numRuns: 100 };

const shaArb = fc.stringMatching(/^[0-9a-f]{40}$/);
/** Subjects and unknowns: printable, trimmed, non-blank, never a raw marker. */
const textArb = fc
  .stringMatching(/^[A-Za-z][A-Za-z0-9 ,.]{0,30}[A-Za-z0-9]$/)
  .filter((s) => s.trim() === s);

const turnArb = fc
  .record({
    shas: fc.uniqueArray(shaArb, { minLength: 0, maxLength: 8, selector: (s) => s.slice(0, 7) }),
    unknowns: fc.uniqueArray(textArb, { maxLength: 5 }),
    note: fc.option(textArb, { nil: undefined }),
    prose: textArb,
  })
  .map(({ shas, unknowns, note, prose }) => ({
    shas,
    unknowns,
    note,
    turn: {
      ghostText: `${prose} ${shas.map((s) => `[SHA:${s}]`).join(" ")}`,
      citations: shas.map((sha) => ({ sha, short_sha: sha.slice(0, 7), message: "Subject" })),
      timeline: shas.map((sha, i) => ({
        sha,
        subject: `Subject ${i}`,
        date: "2024-01-02",
        stage: "modified",
        basis: i % 2 ? "inferred" : "documented",
      })),
      timelineNote: note,
      unknowns,
    },
  }));

describe("Property 49: Copy Answer text contains every evidence element", () => {
  it("has every short SHA, every unknown, the note, and no raw [SHA: markers", () => {
    fc.assert(
      fc.property(turnArb, ({ shas, unknowns, note, turn }) => {
        const out = formatAnswerForCopy(turn);
        for (const sha of shas) expect(out).toContain(sha.slice(0, 7));
        for (const u of unknowns) expect(out).toContain(u);
        if (unknowns.length > 0) expect(out).toContain("Unknowns:");
        if (note) expect(out).toContain(note);
        if (shas.length > 0) expect(out).toContain("Cited commits:");
        expect(out).not.toContain("[SHA:");
        expect(out).not.toMatch(/[0-9a-f]{40}/);
      }),
      RUNS,
    );
  });

  it("lists each cited commit once even when the answer repeats it", () => {
    const sha = "a".repeat(40);
    const out = formatAnswerForCopy({
      ghostText: `One [SHA:${sha}] two [SHA:${sha}]`,
      citations: [{ sha }, { sha }],
    });
    expect(out.match(/- aaaaaaa/g)).toHaveLength(1);
    expect(out).toBe("One (aaaaaaa) two (aaaaaaa)\n\nCited commits:\n- aaaaaaa");
  });
});

describe("Property 50: Evidence summary count matches unique verified citations", () => {
  it("counts unique SHAs and is hidden for 0", () => {
    fc.assert(
      fc.property(fc.uniqueArray(shaArb, { maxLength: 10 }), fc.nat({ max: 3 }), (shas, dupes) => {
        const withDupes = [...shas, ...shas.slice(0, dupes)].map((sha) => ({ sha }));
        expect(countUniqueCitations(withDupes)).toBe(shas.length);
        const label = evidenceSummary(withDupes, "answered");
        if (shas.length === 0) expect(label).toBeNull();
        else expect(label).toBe(shas.length === 1 ? "1 commit cited" : `${shas.length} commits cited`);
      }),
      RUNS,
    );
  });

  it("is hidden for refusals even when citations exist", () => {
    const c = [{ sha: "a".repeat(40) }];
    expect(evidenceSummary(c, "unknown")).toBeNull();
    expect(evidenceSummary(c, "not_ingested")).toBeNull();
    expect(evidenceSummary(c, "partial")).toBe("1 commit cited");
  });
});
