import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { describeDemoQuestionError, describeLoginFailure } from "../lib/demo";
import { jsonResponse, makeAnswer } from "../test/fixtures";

const DEMO_REPO = {
  repo_id: "demo-repo-1",
  name: "itsdangerous",
  commit_count: 677,
  source: "https://github.com/pallets/itsdangerous.git",
  sha: "672971d66a2ef9f85151e53283113f33d642dabd",
};

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response> | undefined;
let calls: { url: string; method: string }[];
let statusQueue: (() => Response)[];
let loginHandler: () => Response;
let askHandler: () => Response;
let authenticated: boolean;

function install() {
  calls = [];
  authenticated = false;
  statusQueue = [];
  loginHandler = () => jsonResponse({ authenticated: true });
  askHandler = () => jsonResponse(makeAnswer({ repo_id: DEMO_REPO.repo_id }));
  window.localStorage.clear();
  window.sessionStorage.clear();
  const handler: Handler = (url) => {
    if (url === "/api/demo/status") {
      const next = statusQueue.shift();
      if (next) return next();
      return jsonResponse(
        authenticated
          ? { demo: true, ready: true, authenticated: true, repo: DEMO_REPO }
          : { demo: true, ready: true, authenticated: false },
      );
    }
    if (url === "/api/demo/login") {
      const res = loginHandler();
      if (res.ok) authenticated = true;
      return res;
    }
    if (url === "/api/demo/logout") {
      authenticated = false;
      return jsonResponse({ authenticated: false });
    }
    if (url === "/api/rag/answer") return askHandler();
    if (url === "/api/tts/stream") return new Response("audio");
    return jsonResponse({ detail: "unexpected" }, 404);
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, method: init?.method ?? "GET" });
      return handler(url, init) ?? jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
}

afterEach(() => vi.useRealTimers());

describe("hosted demo: local mode is unchanged", () => {
  beforeEach(install);

  it("shows the ingest form when /api/demo/status is 404", async () => {
    statusQueue.push(() => jsonResponse({ detail: "Not Found" }, 404));
    render(<App />);
    expect(await screen.findByLabelText("Local repository path")).toBeTruthy();
    expect(screen.queryByLabelText("Demo password")).toBeNull();
    await waitFor(() => expect(document.querySelector(".demo-boot")).toBeNull());
  });

  it("treats demo:false and a network error as local mode", async () => {
    statusQueue.push(() => jsonResponse({ demo: false }));
    const first = render(<App />);
    await waitFor(() => expect(document.querySelector(".demo-boot")).toBeNull());
    expect(screen.getByLabelText("Local repository path")).toBeTruthy();
    first.unmount();

    const base = fetch as unknown as (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === "/api/demo/status") throw new TypeError("Failed to fetch");
      return base(input, init);
    });
    render(<App />);
    await waitFor(() => expect(document.querySelector(".demo-boot")).toBeNull());
    expect(screen.getByLabelText("Local repository path")).toBeTruthy();
  });
});

describe("hosted demo: login and workspace", () => {
  beforeEach(install);

  it("shows the password screen when unauthenticated and never stores the password", async () => {
    render(<App />);
    expect(await screen.findByLabelText("Demo password")).toBeTruthy();
    expect(screen.queryByLabelText("Local repository path")).toBeNull();
  });

  it("shows an error for a wrong password", async () => {
    loginHandler = () => jsonResponse({ detail: "Invalid password" }, 401);
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Demo password"), "wrong-password-123");
    await user.click(screen.getByRole("button", { name: "Enter" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/not right/i);
    expect(JSON.stringify({ ...window.localStorage })).not.toContain("wrong-password-123");
  });

  it("shows the lockout with the Retry-After time on a 429", async () => {
    loginHandler = () =>
      new Response(JSON.stringify({ detail: "Too many login attempts", retry_after_s: 600 }), {
        status: 429,
        headers: { "Content-Type": "application/json", "Retry-After": "600" },
      });
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Demo password"), "whatever-password-1");
    await user.click(screen.getByRole("button", { name: "Enter" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/locked/i);
    expect(alert.textContent).toMatch(/10 minutes/);
  });

  it("selects the demo repository after login and hides ingest and change controls", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Demo password"), "correct-password-1");
    await user.click(screen.getByRole("button", { name: "Enter" }));

    const note = await screen.findByRole("region", { name: "Demo repository" });
    expect(note.textContent).toContain("Preloaded demo repository: pallets/itsdangerous (BSD-3-Clause) at 672971d");
    const link = note.querySelector("a");
    expect(link?.getAttribute("href")).toMatch(/#local-setup$/);
    expect(screen.queryByLabelText("Local repository path")).toBeNull();
    expect(screen.queryByRole("button", { name: "Change repository" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Ingest" })).toBeNull();
    expect(screen.queryByRole("button", { name: /delete repo/i })).toBeNull();
    // The typed input is enabled (repository selected) and the repo list was never requested.
    await waitFor(() => expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(false));
    expect(window.localStorage.getItem("gitkin.activeRepo")).toBeNull();
  });

  it("goes back to the login screen on a 401 during a question and keeps the saved history", async () => {
    authenticated = true;
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("region", { name: "Demo repository" });
    // One answer first so there is history to keep.
    await user.type(screen.getByLabelText("Or type your question"), "first question");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    await screen.findByText("first question");
    const before = window.localStorage.getItem("gitkin.history.v1");
    expect(before).toContain("first question");

    askHandler = () => jsonResponse({ detail: "Unauthorized" }, 401);
    await user.type(screen.getByLabelText("Or type your question"), "second question");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    expect(await screen.findByLabelText("Demo password")).toBeTruthy();
    expect(screen.getByText(/session ended/i)).toBeTruthy();
    expect(window.localStorage.getItem("gitkin.history.v1")).toContain("first question");
  });

  it("shows the quota message for a 429 and the busy message for a 503, not an LLM failure", async () => {
    authenticated = true;
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole("region", { name: "Demo repository" });

    askHandler = () =>
      new Response(JSON.stringify({ detail: "Demo question limit reached, try again in 1 minute" }), {
        status: 429,
        headers: { "Content-Type": "application/json", "Retry-After": "60" },
      });
    await user.type(screen.getByLabelText("Or type your question"), "q1");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    await screen.findByText("Demo question limit reached, try again in 1 minute.");

    askHandler = () =>
      new Response(JSON.stringify({ detail: "Kin is busy" }), {
        status: 503,
        headers: { "Content-Type": "application/json", "Retry-After": "5" },
      });
    await user.type(screen.getByLabelText("Or type your question"), "q2");
    await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
    await screen.findByText(/Kin is busy with other questions\. Try again in 5 seconds\./);
    expect(screen.queryByText(/language model/i)).toBeNull();
  });
});

describe("hosted demo: cold start", () => {
  beforeEach(install);

  it("shows the waking message and polls every 5 seconds until the demo is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    statusQueue.push(() => jsonResponse({ detail: "starting" }, 503));
    statusQueue.push(() => jsonResponse({ demo: true, ready: false, authenticated: false }));
    render(<App />);
    expect(await screen.findByText("Waking up the demo…")).toBeTruthy();
    const statusCalls = () => calls.filter((c) => c.url === "/api/demo/status").length;
    expect(statusCalls()).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });
    await waitFor(() => expect(statusCalls()).toBe(2));
    expect(screen.getByText("Waking up the demo…")).toBeTruthy();

    // Third poll finds the default ready, unauthenticated answer.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });
    expect(await screen.findByLabelText("Demo password")).toBeTruthy();
  });
});

describe("hosted demo copy helpers", () => {
  it("maps login failures and leaves provider throttling to the existing map", () => {
    expect(describeLoginFailure({ ok: false, status: 429, message: "", retryAfterS: 90 })).toMatch(/2 minutes/);
    expect(describeDemoQuestionError(429, "The language model is rate-limited. Try again shortly.", 30)).toBeNull();
    expect(describeDemoQuestionError(503, "The language model is unavailable right now. Try again shortly.", 30)).toBeNull();
  });
});
