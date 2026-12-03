import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { resolveAppUrl, shouldShowLocalNote, DEFAULT_APP_URL } from "../../src/config";

describe("resolveAppUrl", () => {
  it("defaults when unset or blank", () => {
    expect(resolveAppUrl(undefined)).toBe("http://localhost:5173");
    expect(resolveAppUrl("")).toBe(DEFAULT_APP_URL);
    expect(resolveAppUrl("   ")).toBe(DEFAULT_APP_URL);
  });

  it("accepts and trims http and https URLs", () => {
    expect(resolveAppUrl(" https://app.example.com/x ")).toBe("https://app.example.com/x");
    expect(resolveAppUrl("http://localhost:3000")).toBe("http://localhost:3000");
  });

  it("rejects non-http schemes and garbage", () => {
    for (const bad of ["javascript:alert(1)", "ftp://x.com", "not a url", "//x.com", "http://"]) {
      expect(resolveAppUrl(bad)).toBe(DEFAULT_APP_URL);
    }
  });

  // Property 57. Validates: Requirements 85.7
  it("property: valid http(s) URLs return trimmed, everything else the default", () => {
    fc.assert(
      fc.property(fc.option(fc.string(), { nil: undefined }), (s) => {
        const out = resolveAppUrl(s);
        let valid = false;
        if (typeof s === "string" && s.trim()) {
          try {
            const u = new URL(s.trim());
            valid = (u.protocol === "http:" || u.protocol === "https:") && !!u.hostname;
          } catch {
            valid = false;
          }
        }
        expect(out).toBe(valid ? (s as string).trim() : DEFAULT_APP_URL);
      }),
    );
    fc.assert(
      fc.property(fc.webUrl(), fc.nat(3), (url, pad) => {
        expect(resolveAppUrl(" ".repeat(pad) + url + " ".repeat(pad))).toBe(url);
      }),
    );
  });
});

describe("shouldShowLocalNote", () => {
  // Phase 16, task 97. Validates: Requirements 97.3
  it("shows the local-install note unless VITE_APP_HOSTED is true", () => {
    for (const v of [undefined, "", "   ", "false", "0", "no", "yes"]) expect(shouldShowLocalNote(v)).toBe(true);
    for (const v of ["true", " TRUE ", "True", "1"]) expect(shouldShowLocalNote(v)).toBe(false);
  });

  it("is independent of resolveAppUrl", () => {
    expect(resolveAppUrl("https://app.example.com")).toBe("https://app.example.com");
    expect(shouldShowLocalNote(undefined)).toBe(true);
  });
});

describe("hosted-demo note markup", () => {
  // Phase 17, task 108. Validates: Requirements 109.4, 109.5
  const html = readFileSync(resolve(process.cwd(), "index.html"), "utf8");

  it("pairs every local note with a hosted note that is hidden until the hosted flag is set", () => {
    const local = html.match(/data-local-note/g)?.length ?? 0;
    const hosted = html.match(/<p class="launch-note" data-hosted-note hidden>/g)?.length ?? 0;
    expect(local).toBe(2);
    expect(hosted).toBe(local);
  });

  it("describes the hosted demo without unlimited or perfect claims", () => {
    const note = html.match(/data-hosted-note hidden>([^<]*)</)?.[1] ?? "";
    expect(note).toContain("pallets/itsdangerous");
    expect(note).toContain("677 commits");
    expect(note).toMatch(/about a minute/);
    expect(note).not.toMatch(/unlimited|perfect|always/i);
  });
});
