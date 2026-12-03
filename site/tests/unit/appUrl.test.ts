import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { resolveAppUrl, DEFAULT_APP_URL } from "../../src/config";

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
