// Feature: necrocommit, Property 18: ingest error mapping is total
// **Validates: Requirements 17.4**
import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { mapIngestError } from "../ingestPhase";

const CATEGORIES = ["invalid_path", "not_git_repo", "path_not_allowed", "upstream_error"];

const statusArb = fc.oneof(
  fc.integer(),
  fc.integer({ min: 0, max: 700 }),
  fc.constant(NaN),
  fc.constant(Infinity),
  fc.constant(-Infinity),
);
const detailArb = fc.oneof(
  fc.string(),
  fc.string({ unit: "binary" }),
  fc.constant(undefined),
  fc.constant(null),
  fc.integer(),
  fc.object(),
  fc.array(fc.string()),
);

describe("Property 18: ingest error mapping is total", () => {
  it("returns a known category and non-empty message for any input", () => {
    fc.assert(
      fc.property(statusArb, detailArb, (status, detail) => {
        const r = mapIngestError(status, detail as unknown as string);
        expect(CATEGORIES).toContain(r.category);
        expect(typeof r.message).toBe("string");
        expect(r.message.length).toBeGreaterThan(0);
      }),
      { numRuns: 300 },
    );
  });

  it("never echoes raw HTML or the detail text in the message", () => {
    fc.assert(
      fc.property(statusArb, fc.string({ minLength: 1 }), (status, inner) => {
        const detail = `<script>alert(1)</script><b>${inner}</b>`;
        const r = mapIngestError(status, detail);
        expect(r.message).not.toContain("<script");
        expect(r.message).not.toContain(detail);
      }),
      { numRuns: 200 },
    );
  });

  describe("classification of real backend strings", () => {
    it("not a valid Git repository -> not_git_repo", () => {
      expect(mapIngestError(400, "Not a valid Git repository: C:\\x\\y").category).toBe("not_git_repo");
    });
    it("outside the allowed repository roots -> path_not_allowed", () => {
      expect(
        mapIngestError(400, "repo_path is outside the allowed repository roots").category,
      ).toBe("path_not_allowed");
    });
    it("403 -> path_not_allowed", () => {
      expect(mapIngestError(403, "").category).toBe("path_not_allowed");
    });
    it("repo_path is required -> invalid_path", () => {
      expect(mapIngestError(400, "repo_path is required").category).toBe("invalid_path");
    });
    it("must be an absolute path -> invalid_path", () => {
      expect(mapIngestError(400, "repo_path must be an absolute path").category).toBe("invalid_path");
    });
    it("5xx and status 0 -> upstream_error", () => {
      expect(mapIngestError(500, "boom").category).toBe("upstream_error");
      expect(mapIngestError(503, "").category).toBe("upstream_error");
      expect(mapIngestError(0, "Failed to fetch").category).toBe("upstream_error");
    });
  });
});
