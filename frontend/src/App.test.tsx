import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { SHA_A, SHA_B, jsonResponse, makeAnswer, makeCommit } from "./test/fixtures";

type Call = { url: string; method: string; body: unknown };
let calls: Call[];

let listedRepos: { repo_id: string; name: string; path: string; commit_count: number }[] = [];

function installFetch() {
  calls = [];
  listedRepos = [];
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      calls.push({ url, method, body });
      if (url === "/api/ingest") {
        return jsonResponse({ ingested: 2, skipped: 0, errors: [], repo_id: "r1", repo_name: "demo", commit_count: 2 });
      }
      if (url === "/api/repos") return jsonResponse({ repos: listedRepos });
      if (url === "/api/rag/answer") return jsonResponse(makeAnswer());
      if (url === "/api/tts/stream") return new Response("audio");
      if (url.startsWith("/api/repos/")) {
        const sha = url.includes(SHA_B) ? SHA_B : SHA_A;
        return jsonResponse(makeCommit({ sha, short_sha: sha.slice(0, 7) }));
      }
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
}

async function ingest(user: ReturnType<typeof userEvent.setup>) {
  // The panel is neutral while a saved repository is being validated; wait for it to settle.
  await waitFor(() =>
    expect(
      screen.queryByLabelText("Local repository path") ?? screen.queryByRole("button", { name: "Change repository" }),
    ).not.toBeNull(),
  );
  const change = screen.queryByRole("button", { name: "Change repository" });
  if (change) await user.click(change);
  await user.type(screen.getByLabelText("Local repository path"), "/tmp/demo");
  await user.click(screen.getByRole("button", { name: "Ingest" }));
  await screen.findByText("demo");
}

async function ask(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Or type your question"), "why the lock?");
  await user.click(screen.getByRole("button", { name: "Ask Kin this question" }));
  await screen.findByRole("region", { name: "Commit timeline" });
}

describe("App typed-question flow", () => {
  beforeEach(installFetch);

  it("keeps the typed input disabled until a repository is ingested", () => {
    render(<App />);
    expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(true);
    expect(calls.find((c) => c.url === "/api/rag/answer")).toBeUndefined();
  });

  it("asks with the repo id and renders the answer, citation badge and timeline", async () => {
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);
    await ask(user);

    const answerCall = calls.find((c) => c.url === "/api/rag/answer");
    expect(answerCall?.body).toEqual({ question: "why the lock?", repo_id: "r1" });

    const history = screen.getByLabelText("Conversation history");
    expect(within(history).getByText("why the lock?")).toBeTruthy();
    expect(within(history).getByText(/I added the lock\./)).toBeTruthy();
    expect(within(history).getByRole("button", { name: "View commit aaaaaaa" })).toBeTruthy();
    expect(within(history).getByText("Order is not causation.")).toBeTruthy();
  });

  it("clicking a timeline node opens the commit drawer for that SHA and turn", async () => {
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);
    await ask(user);

    await user.click(screen.getByRole("button", { name: /Open commit bbbbbbb/ }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("Full commit context");
    expect(calls.some((c) => c.url === `/api/repos/r1/commits/${SHA_B}?turn_id=turn-1`)).toBe(true);
  });

  it("clicking a citation badge opens the drawer and Escape closes it", async () => {
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);
    await ask(user);

    await user.click(screen.getByRole("button", { name: "View commit aaaaaaa" }));
    await screen.findByRole("dialog");
    await waitFor(() => expect(calls.some((c) => c.url.includes(`/commits/${SHA_A}`))).toBe(true));

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("App persistence", () => {
  beforeEach(installFetch);

  const stored = {
    turnId: "turn-9",
    repoId: "r1",
    question: "why the cache?",
    answer: "Because of load.",
    citations: [] as string[],
    timeline: [] as unknown[],
    at: 1,
  };

  it("restores a listed repo and its turns without playing audio", async () => {
    listedRepos = [{ repo_id: "r1", name: "demo", path: "/tmp/demo", commit_count: 2 }];
    window.localStorage.setItem("gitkin.activeRepo", "r1");
    window.sessionStorage.setItem("gitkin.turns.r1", JSON.stringify([stored]));
    render(<App />);

    await screen.findByText("demo");
    const history = await screen.findByLabelText("Conversation history");
    expect(within(history).getByText("why the cache?")).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/tts/stream")).toBe(false);
  });

  it("drops a saved repo that is no longer listed", async () => {
    window.localStorage.setItem("gitkin.activeRepo", "gone");
    render(<App />);

    await waitFor(() => expect(window.localStorage.getItem("gitkin.activeRepo")).toBeNull());
    expect(screen.queryByLabelText("Conversation history")).toBeNull();
  });

  it("shows only the new repo's turns after ingesting a different repo", async () => {
    listedRepos = [{ repo_id: "r1", name: "demo", path: "/tmp/demo", commit_count: 2 }];
    window.localStorage.setItem("gitkin.activeRepo", "other");
    window.sessionStorage.setItem("gitkin.turns.other", JSON.stringify([{ ...stored, repoId: "other" }]));
    const user = userEvent.setup();
    render(<App />);
    await ingest(user);
    expect(screen.queryByText("why the cache?")).toBeNull();
    expect(window.localStorage.getItem("gitkin.activeRepo")).toBe("r1");
  });
});
