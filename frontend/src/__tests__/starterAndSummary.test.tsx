import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse, makeAnswer } from "../test/fixtures";

type Call = { url: string; method: string; body: unknown };
let calls: Call[];

beforeEach(() => {
  calls = [];
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      calls.push({ url, method: init?.method ?? "GET", body });
      if (url === "/api/ingest") {
        return jsonResponse({ ingested: 3, skipped: 2, errors: [], repo_id: "r1", repo_name: "demo", commit_count: 5 });
      }
      if (url === "/api/repos") return jsonResponse({ repos: [] });
      if (url === "/api/rag/answer") return jsonResponse(makeAnswer());
      if (url === "/api/tts/stream") return new Response("audio");
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

async function ingest(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Local repository path"), "/tmp/demo");
  await user.click(screen.getByRole("button", { name: "Ingest" }));
  await screen.findByRole("group", { name: "Starter questions" });
}

describe("Built with Kiro badge", () => {
  it("says Built with Kiro", () => {
    render(<App />);
    expect(screen.getByRole("link", { name: /Built with Kiro/ })).toBeTruthy();
    expect(screen.queryByText(/Powered by Kiro/)).toBeNull();
  });
});

describe("Starter questions", () => {
  it("are absent before ingest", () => {
    render(<App />);
    expect(screen.queryByRole("group", { name: "Starter questions" })).toBeNull();
  });

  it("make no answer or TTS call until clicked, then post the question text", async () => {
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);

    const group = screen.getByRole("group", { name: "Starter questions" });
    const buttons = within(group).getAllByRole("button");
    expect(buttons.length).toBeGreaterThanOrEqual(3);
    expect(buttons.length).toBeLessThanOrEqual(4);
    expect(calls.some((c) => c.url === "/api/rag/answer" || c.url === "/api/tts/stream")).toBe(false);

    const text = buttons[1].textContent ?? "";
    await user.click(buttons[1]);
    await waitFor(() => expect(calls.some((c) => c.url === "/api/rag/answer")).toBe(true));
    expect(calls.find((c) => c.url === "/api/rag/answer")?.body).toEqual({ question: text, repo_id: "r1" });
  });
});

describe("Ingest summary and Details toggle", () => {
  it("shows repo name and commit count, with counters hidden until Details is expanded", async () => {
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);

    const panel = screen.getByRole("region", { name: "Ingest repository" });
    expect(within(panel).getByText("demo · 5 commits")).toBeTruthy();

    const toggle = within(panel).getByRole("button", { name: "Details" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    const region = document.getElementById(toggle.getAttribute("aria-controls") ?? "");
    expect(region).not.toBeNull();
    expect(region?.hidden).toBe(true);
    // ByRole skips elements removed from the accessibility tree.
    expect(within(panel).queryAllByRole("definition")).toHaveLength(0);

    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(region?.hidden).toBe(false);
    expect(within(panel).getByText("unreadable")).toBeTruthy();
    expect(within(panel).getAllByRole("definition")).toHaveLength(3);

    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(within(panel).queryAllByRole("definition")).toHaveLength(0);
  });
});
