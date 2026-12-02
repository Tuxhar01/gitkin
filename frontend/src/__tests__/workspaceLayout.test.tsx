import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse, makeAnswer } from "../test/fixtures";

/**
 * Phase 13, task 79 (Requirements 68, 69, 70): one repository view drives the pill,
 * the panel and the empty state; the composer sits under a scrolling conversation;
 * the microphone is the centred, prominent control.
 */

const css = (rel: string) => readFileSync(resolve(__dirname, "..", rel), "utf8");
const repo = { repo_id: "r1", name: "alpha", path: "/tmp/alpha", commit_count: 12 };

type Call = { url: string; method: string; body: unknown };
let calls: Call[];
let reposResponse: () => Promise<Response>;
let ingestResponse: () => Promise<Response>;
let answerResponse: () => Promise<Response>;

beforeEach(() => {
  calls = [];
  window.localStorage.clear();
  window.sessionStorage.clear();
  reposResponse = async () => jsonResponse({ repos: [] });
  ingestResponse = async () =>
    jsonResponse({ ingested: 3, skipped: 2, errors: [], repo_id: "r1", repo_name: "demo", commit_count: 5 });
  answerResponse = async () => jsonResponse(makeAnswer());
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      calls.push({ url, method: init?.method ?? "GET", body });
      if (url === "/api/repos") return reposResponse();
      if (url === "/api/ingest") return ingestResponse();
      if (url === "/api/rag/answer") return answerResponse();
      if (url === "/api/tts/stream") return new Response("audio");
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

const main = () => document.getElementById("main") as HTMLElement;
const panel = () => screen.getByRole("region", { name: "Ingest repository" });

describe("repoView drives the pill, panel and empty state", () => {
  it("none: onboarding heading, path form and ingest instructions", async () => {
    render(<App />);
    await waitFor(() => expect(calls.some((c) => c.url === "/api/repos")).toBe(true));
    expect(main().dataset.repoView).toBe("none");
    expect(within(screen.getByRole("banner")).getByText("Awaiting repository")).toBeTruthy();
    expect(within(panel()).getByText(/Step 1/)).toBeTruthy();
    expect(within(panel()).getByLabelText("Local repository path")).toBeTruthy();
    expect(screen.getByText(/Ingest a repository in step 1/)).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Starter questions" })).toBeNull();
  });

  it("pending: neutral checking state while a saved repository is validated", async () => {
    window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
    let release: (r: Response) => void = () => undefined;
    reposResponse = () => new Promise<Response>((resolve) => (release = resolve));
    render(<App />);
    expect(main().dataset.repoView).toBe("pending");
    expect(within(screen.getByRole("banner")).getByText("Checking repository…")).toBeTruthy();
    expect(within(panel()).getByText("Checking saved repository…")).toBeTruthy();
    expect(within(panel()).queryByLabelText("Local repository path")).toBeNull();
    expect(screen.queryByText(/Ingest a repository in step 1/)).toBeNull();

    release(jsonResponse({ repos: [repo] }));
    await within(screen.getByRole("banner")).findByText("alpha");
    expect(main().dataset.repoView).toBe("connected");
  });

  it("ingesting: indexing copy, progress and no onboarding heading", async () => {
    ingestResponse = () => new Promise<Response>(() => undefined);
    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText("Local repository path"), "/tmp/demo");
    await user.click(screen.getByRole("button", { name: "Ingest" }));

    expect(main().dataset.repoView).toBe("ingesting");
    expect(screen.getByText("Ingesting…")).toBeTruthy();
    expect(within(panel()).queryByText(/Step 1/)).toBeNull();
    expect(screen.getByText(/Kin is indexing your repository/)).toBeTruthy();
  });

  it("connected without turns: compact summary, invitation and starter cards, no onboarding", async () => {
    window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
    reposResponse = async () => jsonResponse({ repos: [repo] });
    render(<App />);
    await within(screen.getByRole("banner")).findByText("alpha");

    expect(main().dataset.repoView).toBe("connected");
    expect(screen.getByText(/Kin is ready\. Ask by voice or text/)).toBeTruthy();
    expect(screen.getByRole("group", { name: "Starter questions" })).toBeTruthy();
    expect(screen.queryByText(/Ingest a repo,/)).toBeNull();
    expect(within(panel()).getByText("alpha · 12 commits")).toBeTruthy();
  });

  it("connected with turns: no onboarding or starter cards", async () => {
    window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
    reposResponse = async () => jsonResponse({ repos: [repo] });
    const user = userEvent.setup();
    render(<App />);
    await within(screen.getByRole("banner")).findByText("alpha");
    await waitFor(() =>
      expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(false),
    );
    await user.type(screen.getByLabelText("Or type your question"), "why the cache?");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));

    await screen.findByLabelText("Conversation history");
    expect(screen.queryByRole("group", { name: "Starter questions" })).toBeNull();
    expect(screen.queryByText(/Kin is ready\. Ask by voice or text/)).toBeNull();
    expect(screen.queryByText(/Ingest a repository in step 1/)).toBeNull();
  });
});

describe("Change repository", () => {
  it("reveals the path form without deleting anything or calling DELETE", async () => {
    window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
    reposResponse = async () => jsonResponse({ repos: [repo] });
    const user = userEvent.setup();
    render(<App />);
    await within(screen.getByRole("banner")).findByText("alpha");
    expect(within(panel()).queryByLabelText("Local repository path")).toBeNull();

    const change = within(panel()).getByRole("button", { name: "Change repository" });
    await user.click(change);

    expect(within(panel()).getByLabelText("Local repository path")).toBeTruthy();
    expect(within(panel()).getByRole("button", { name: "Ingest" })).toBeTruthy();
    expect(window.localStorage.getItem("gitkin.activeRepo")).toBe("r1");
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    // The connected state is untouched.
    expect(within(screen.getByRole("banner")).getByText("alpha")).toBeTruthy();
  });
});

describe("Composer", () => {
  async function connect() {
    window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
    reposResponse = async () => jsonResponse({ repos: [repo] });
    render(<App />);
    await within(screen.getByRole("banner")).findByText("alpha");
    await waitFor(() =>
      expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(false),
    );
  }

  it("sits below the scrolling message list, not inside it", async () => {
    await connect();
    const scroll = screen.getByTestId("transcript-scroll");
    const dock = screen.getByTestId("voice-dock");
    expect(scroll.contains(dock)).toBe(false);
    expect(dock.parentElement).toBe(scroll.parentElement);
    expect(scroll.compareDocumentPosition(dock) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("region", { name: "Transcript" }).contains(dock)).toBe(true);
    expect(within(dock).getByLabelText("Or type your question")).toBeTruthy();
    expect(within(dock).getByRole("button", { name: "Stop Kin and cancel the current request" })).toBeTruthy();
  });

  it("keeps the history inside the scroll container and styles it as one", async () => {
    await connect();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Or type your question"), "why the cache?");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    const history = await screen.findByLabelText("Conversation history");
    expect(screen.getByTestId("transcript-scroll").contains(history)).toBe(true);
    expect(css("App.css")).toMatch(/\.transcript__scroll\s*\{[^}]*overflow-y:\s*auto/);
  });

  it("submits through askTyped with the active repo_id", async () => {
    await connect();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Or type your question"), "why the cache?");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/rag/answer")).toBe(true));
    expect(calls.find((c) => c.url === "/api/rag/answer")?.body).toEqual({
      question: "why the cache?",
      repo_id: "r1",
    });
  });

  it("Stop works from the composer while a question is in flight", async () => {
    answerResponse = () => new Promise<Response>(() => undefined);
    await connect();
    const user = userEvent.setup();
    const stop = screen.getByRole("button", { name: "Stop Kin and cancel the current request" });
    expect((stop as HTMLButtonElement).disabled).toBe(true);

    await user.type(screen.getByLabelText("Or type your question"), "why the cache?");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    await waitFor(() => expect((stop as HTMLButtonElement).disabled).toBe(false));

    await user.click(stop);
    await waitFor(() => expect((stop as HTMLButtonElement).disabled).toBe(true));
    expect(screen.getByText("Kin is ready")).toBeTruthy();
  });
});

describe("Voice identity", () => {
  it("keeps the Press to ask Kin name, and puts the mic before the status in the voice card", () => {
    render(<App />);
    const voice = screen.getByRole("region", { name: "Voice chat" });
    expect(within(voice).getByText("Press to ask Kin")).toBeTruthy();
    const mic = within(voice).getByRole("button", { name: "Start recording" });
    const status = voice.querySelector("[data-status]") as HTMLElement;
    expect(status).toBeTruthy();
    expect(mic.compareDocumentPosition(voice.querySelector(".status-indicator") as Element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(voice.querySelector(".voice-panel__controls")?.getAttribute("data-status")).toBe("idle");
  });

  it("makes the mic at least 88px and animates processing with transform and opacity only", () => {
    const mic = css("components/MicRecorder.css");
    const size = /\.mic-recorder__button\s*\{[^}]*width:\s*(\d+)px/.exec(mic);
    expect(Number(size?.[1])).toBeGreaterThanOrEqual(88);
    expect(Number(size?.[1])).toBeLessThanOrEqual(96);

    const keyframes = /@keyframes mic-arc\s*\{([^@]*?)\n\}/.exec(mic)?.[1] ?? "";
    expect(keyframes).toMatch(/transform:\s*rotate/);
    expect(keyframes).not.toMatch(/box-shadow|filter|drop-shadow/);

    const block = mic.slice(mic.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(block).toMatch(/data-status="investigating"[^{]*::after[^{]*\{[^}]*animation:\s*none/);
    expect(mic).not.toMatch(/filter\s*:/);
  });
});
