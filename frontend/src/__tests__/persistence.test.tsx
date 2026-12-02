import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse } from "../test/fixtures";

type Repo = { repo_id: string; name: string; path: string; commit_count: number };

let listed: Repo[];
let reposResponse: () => Response | Promise<Response>;
let ingestResult: Record<string, unknown>;

const repoA: Repo = { repo_id: "r1", name: "alpha", path: "/tmp/alpha", commit_count: 2 };

function storedTurn(repoId: string, question: string) {
  return {
    turnId: `turn-${repoId}`,
    repoId,
    question,
    answer: "An answer.",
    citations: [] as string[],
    timeline: [] as unknown[],
    at: 1,
  };
}

beforeEach(() => {
  listed = [];
  reposResponse = () => jsonResponse({ repos: listed });
  ingestResult = { ingested: 1, skipped: 0, errors: [], repo_id: "r2", repo_name: "beta", commit_count: 1 };
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/repos") return reposResponse();
      if (url === "/api/ingest") return jsonResponse(ingestResult);
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("App persistence (gaps)", () => {
  it("restores the saved repo when /api/repos lists it", async () => {
    listed = [repoA];
    window.localStorage.setItem("gitkin.activeRepo", "r1");
    render(<App />);
    expect(await screen.findByText("alpha")).toBeTruthy();
    expect(window.localStorage.getItem("gitkin.activeRepo")).toBe("r1");
    await waitFor(() =>
      expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(false),
    );
  });

  it("drops and removes a stale saved repo when other repos are listed", async () => {
    listed = [repoA];
    window.localStorage.setItem("gitkin.activeRepo", "stale");
    render(<App />);
    await waitFor(() => expect(window.localStorage.getItem("gitkin.activeRepo")).toBeNull());
    expect(screen.queryByText("alpha")).toBeNull();
    expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(true);
  });

  it("does not crash when localStorage.getItem throws", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    render(<App />);
    expect(screen.getByRole("heading", { level: 1 })).toBeTruthy();
    await waitFor(() => expect(fetch).toHaveBeenCalledWith("/api/repos", expect.anything()));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("does not crash when setItem throws, and ingest still works", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    const user = userEvent.setup();
    render(<App />);
    await user.type(screen.getByLabelText("Local repository path"), "/tmp/beta");
    await user.click(screen.getByRole("button", { name: "Ingest" }));
    expect(await screen.findByText("beta")).toBeTruthy();
  });

  it("shows only the new repo's turns after ingesting another repo", async () => {
    listed = [repoA];
    window.localStorage.setItem("gitkin.activeRepo", "r1");
    window.sessionStorage.setItem("gitkin.turns.r1", JSON.stringify([storedTurn("r1", "question for alpha")]));
    window.sessionStorage.setItem("gitkin.turns.r2", JSON.stringify([storedTurn("r2", "question for beta")]));
    const user = userEvent.setup();
    render(<App />);

    const history = await screen.findByLabelText("Conversation history");
    expect(within(history).getByText("question for alpha")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Change repository" }));
    await user.type(screen.getByLabelText("Local repository path"), "/tmp/beta");
    await user.click(screen.getByRole("button", { name: "Ingest" }));
    await screen.findByText("beta");

    const after = await screen.findByLabelText("Conversation history");
    expect(within(after).getByText("question for beta")).toBeTruthy();
    expect(screen.queryByText("question for alpha")).toBeNull();
    expect(window.localStorage.getItem("gitkin.activeRepo")).toBe("r2");
    // The previous repo's saved turns stay untouched.
    expect(window.sessionStorage.getItem("gitkin.turns.r1")).toContain("question for alpha");
  });

  it("renders with no error alert when /api/repos returns 500", async () => {
    reposResponse = () => jsonResponse({ detail: "boom" }, 500);
    window.localStorage.setItem("gitkin.activeRepo", "r1");
    render(<App />);
    await waitFor(() => expect(fetch).toHaveBeenCalledWith("/api/repos", expect.anything()));
    expect(screen.getByRole("heading", { level: 1 })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByLabelText("Conversation history")).toBeNull();
  });

  it("renders with no error alert when /api/repos is a network failure", async () => {
    reposResponse = () => Promise.reject(new TypeError("Failed to fetch"));
    render(<App />);
    await waitFor(() => expect(fetch).toHaveBeenCalledWith("/api/repos", expect.anything()));
    expect(screen.getByRole("heading", { level: 1 })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
