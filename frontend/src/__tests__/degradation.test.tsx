import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse, makeAnswer } from "../test/fixtures";

const css = (rel: string) => readFileSync(resolve(__dirname, "..", rel), "utf8");

/** Body of the first `@media (prefers-reduced-motion: reduce) { ... }` block in a stylesheet. */
function reducedMotionBlock(source: string): string {
  const start = source.indexOf("@media (prefers-reduced-motion: reduce)");
  expect(start).toBeGreaterThanOrEqual(0);
  return source.slice(start);
}

// ---------------------------------------------------------------------------
// Static CSS checks (Requirements 43.1, 43.3, 43.4, 43.6)
// ---------------------------------------------------------------------------

describe("Phase 8 stylesheet rules", () => {
  it("disables animations globally under prefers-reduced-motion", () => {
    const block = reducedMotionBlock(css("style.css"));
    expect(block).toMatch(/animation-iteration-count:\s*1\s*!important/);
    expect(block).toMatch(/animation-duration:\s*0\.001ms\s*!important/);
  });

  it("covers the status-indicator animations in the reduced-motion block", () => {
    const source = css("components/StatusIndicator.css");
    expect(source).toMatch(/@keyframes status-breathe/);
    expect(source).toMatch(/data-status="transcribing"/);
    const block = reducedMotionBlock(source);
    expect(block).toMatch(/data-status="transcribing"[^{]*\{[^}]*animation:\s*none/);
    expect(block).toMatch(/data-status="investigating"/);
    expect(block).toMatch(/\.status-indicator__bar\s*\{[^}]*animation:\s*none/);
  });

  it("covers the mic listening animation in the reduced-motion block", () => {
    const source = css("components/MicRecorder.css");
    expect(source).toMatch(/@keyframes mic-listening/);
    const block = reducedMotionBlock(source);
    expect(block).toMatch(/\.mic-recorder__button--recording[^{]*\{[^}]*animation:\s*none/);
  });

  it("uses no glow or shadow inside animated brand elements", () => {
    expect(css("components/MicRecorder.css")).not.toMatch(/\.mic-recorder__pulse[^{]*\{[^}]*box-shadow/);
    const status = css("components/StatusIndicator.css");
    expect(status).not.toMatch(/\.status-indicator__dot--(recording|speaking)\s*\{[^}]*box-shadow/);
  });

  it("makes the voice control row sticky at the bottom", () => {
    const app = css("App.css");
    expect(app).toMatch(/\.voice-panel__dock\s*\{[^}]*position:\s*sticky;[^}]*bottom:\s*0/);
  });

  it("renders Stop and the typed input inside the sticky control row", () => {
    render(<App />);
    const dock = screen.getByTestId("voice-dock");
    expect(within(dock).getByRole("button", { name: "Stop Kin and cancel the current request" })).toBeTruthy();
    expect(within(dock).getByLabelText("Or type your question")).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------
// Graceful degradation (Requirements 39.1, 39.2, 39.3), mocked fetch
// ---------------------------------------------------------------------------

type Call = { url: string; body: unknown };
let calls: Call[];
let sttStatus: number;
let ttsStatus: number;

class FakeMediaRecorder {
  static isTypeSupported() {
    return true;
  }
  state: "inactive" | "recording" = "inactive";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: ((e: Event) => void) | null = null;
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.onstop?.();
  }
}

const originalMediaDevices = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");

beforeEach(() => {
  calls = [];
  sttStatus = 200;
  ttsStatus = 200;
  window.localStorage.clear();
  window.sessionStorage.clear();

  vi.stubGlobal("MediaRecorder", FakeMediaRecorder);
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) },
  });

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      calls.push({ url, body });
      if (url === "/api/ingest") {
        return jsonResponse({ ingested: 3, skipped: 2, errors: [], repo_id: "r1", repo_name: "demo", commit_count: 5 });
      }
      if (url === "/api/repos") return jsonResponse({ repos: [] });
      if (url === "/api/audio/stt") {
        return sttStatus === 200
          ? jsonResponse({ question: "why the lock?" })
          : jsonResponse({ detail: "Transcription service unavailable" }, sttStatus);
      }
      if (url === "/api/rag/answer") return jsonResponse(makeAnswer());
      if (url === "/api/tts/stream") {
        return ttsStatus === 200
          ? new Response("audio")
          : jsonResponse({ detail: "Speech synthesis service unavailable" }, ttsStatus);
      }
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  if (originalMediaDevices) Object.defineProperty(navigator, "mediaDevices", originalMediaDevices);
  else delete (navigator as unknown as Record<string, unknown>).mediaDevices;
});

async function ingest(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Local repository path"), "/tmp/demo");
  await user.click(screen.getByRole("button", { name: "Ingest" }));
  await screen.findByRole("group", { name: "Starter questions" });
}

describe("Graceful degradation", () => {
  it("keeps the typed input usable after speech-to-text fails", async () => {
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);
    sttStatus = 502;

    await user.click(screen.getByRole("button", { name: "Start recording" }));
    await user.click(await screen.findByRole("button", { name: "Stop recording" }));

    // A Kin-voice error appears, and nothing was sent to the answer endpoint.
    await screen.findByText(/Kin could not make out your words/);
    expect(calls.some((c) => c.url === "/api/audio/stt")).toBe(true);
    expect(calls.some((c) => c.url === "/api/rag/answer")).toBe(false);

    const input = screen.getByLabelText("Or type your question") as HTMLInputElement;
    expect(input.disabled).toBe(false);

    await user.type(input, "why the lock?");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));

    await waitFor(() => expect(calls.some((c) => c.url === "/api/rag/answer")).toBe(true));
    expect(calls.find((c) => c.url === "/api/rag/answer")?.body).toEqual({
      question: "why the lock?",
      repo_id: "r1",
    });
    await screen.findByText(/I added the lock/);
  });

  it("still shows the answer text, with a text-only notice, when text-to-speech fails", async () => {
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);
    ttsStatus = 502;

    await user.type(screen.getByLabelText("Or type your question"), "why the lock?");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));

    await screen.findByText(/I added the lock/);
    await screen.findByText(/shown as text only/);
    expect(calls.some((c) => c.url === "/api/tts/stream")).toBe(true);
  });
});
