// Feature: necrocommit, Property 48: Voice Replies preference round-trips
// **Validates: Requirements 79.1**
import { beforeEach, describe, expect, it, vi } from "vitest";
import fc from "fast-check";
import { VOICE_REPLIES_KEY, loadVoiceReplies, saveVoiceReplies } from "../prefs";

const RUNS = { numRuns: 100 };

beforeEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("Property 48: Voice Replies preference round-trips", () => {
  it("defaults to true when nothing is saved", () => {
    expect(loadVoiceReplies()).toBe(true);
  });

  it("any sequence of sets leaves load equal to the last value, persisted under the key", () => {
    fc.assert(
      fc.property(fc.array(fc.boolean(), { minLength: 1, maxLength: 20 }), (values) => {
        window.localStorage.clear();
        for (const v of values) {
          saveVoiceReplies(v);
          expect(loadVoiceReplies()).toBe(v);
        }
        const last = values[values.length - 1];
        expect(window.localStorage.getItem(VOICE_REPLIES_KEY)).toBe(last ? "true" : "false");
      }),
      RUNS,
    );
  });

  it("any value other than the stored \"false\" reads as true", () => {
    fc.assert(
      fc.property(fc.string().filter((s) => s !== "false"), (junk) => {
        window.localStorage.setItem(VOICE_REPLIES_KEY, junk);
        expect(loadVoiceReplies()).toBe(true);
      }),
      RUNS,
    );
  });

  it("defaults to true and never throws when storage throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(loadVoiceReplies()).toBe(true);
    expect(() => saveVoiceReplies(false)).not.toThrow();
  });
});
