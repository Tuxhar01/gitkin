import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse, makeAnswer } from "../test/fixtures";

/**
 * Task 76: a text-to-speech playback failure (the browser refuses audio.play())
 * keeps the verified answer, citations and earlier turns, and Replay re-fetches
 * speech only. Requirements 66.8, 66.9.
 */

type Call = { url: string };
let calls: Call[];
let turnCounter: number;
const RAW = "NotAllowedError raw browser detail";

beforeEach(() => {
  calls = [];
  turnCounter = 0;
  window.localStorage.clear();
  window.sessionStorage.clear();

  // jsdom has no MediaSource, so the AudioPlayer takes the Blob path.
  (URL as unknown as Record<string, unknown>).createObjectURL = () => "blob:test/1";
  (URL as unknown as Record<string, unknown>).revokeObjectURL = () => undefined;
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(() =>
    Promise.reject(new DOMException(RAW, "NotAllowedError")),
  );
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => undefined);

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push({ url });
      if (url === "/api/ingest") {
        return jsonResponse({ ingested: 3, skipped: 2, errors: [], repo_id: "r1", repo_name: "demo", commit_count: 5 });
      }
      if (url === "/api/repos") return jsonResponse({ repos: [] });
      if (url === "/api/rag/answer") {
        turnCounter += 1;
        return jsonResponse(makeAnswer({ turn_id: `turn-${turnCounter}` }));
      }
      if (url === "/api/tts/stream") return new Response(new Uint8Array([1, 2, 3]));
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("audio playback failure", () => {
  it("keeps text, citations, earlier turns and typed input, and Replay re-fetches speech only", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText("Local repository path"), "/tmp/demo");
    await user.click(screen.getByRole("button", { name: "Ingest" }));
    await screen.findByRole("group", { name: "Starter questions" });

    const input = screen.getByLabelText("Or type your question") as HTMLInputElement;
    await user.type(input, "first question");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    await waitFor(() => expect(screen.getAllByText(/I added the lock/)).toHaveLength(1));
    await screen.findByText(/shown as text only/);

    await user.type(input, "second question");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    await waitFor(() => expect(screen.getAllByText(/I added the lock/)).toHaveLength(2));
    await waitFor(() => expect(screen.getByText(/shown as text only/)).toBeTruthy());

    // Earlier turn and its question are intact; citation badges are rendered.
    expect(screen.getByText("first question")).toBeTruthy();
    expect(screen.getByText("second question")).toBeTruthy();
    expect(screen.getAllByText(/aaaaaaa/).length).toBeGreaterThan(0);
    expect(input.disabled).toBe(false);

    // No raw exception text anywhere in the page.
    expect(document.body.textContent).not.toContain("NotAllowedError");
    expect(document.body.textContent).not.toContain(RAW);

    const answersBefore = calls.filter((c) => c.url === "/api/rag/answer").length;
    const ttsBefore = calls.filter((c) => c.url === "/api/tts/stream").length;
    const replayButtons = screen.getAllByRole("button", { name: "Replay Kin's answer" });
    await user.click(replayButtons[0]);
    await waitFor(() =>
      expect(calls.filter((c) => c.url === "/api/tts/stream").length).toBe(ttsBefore + 1),
    );
    expect(calls.filter((c) => c.url === "/api/rag/answer").length).toBe(answersBefore);
    await waitFor(() => expect(screen.getByText(/shown as text only/)).toBeTruthy());
    expect(document.body.textContent).not.toContain("NotAllowedError");
  });
});
