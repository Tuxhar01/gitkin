import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { SHA_A, SHA_B, jsonResponse, makeAnswer, makeCommit } from "./test/fixtures";

type Call = { url: string; method: string; body: unknown };
let calls: Call[];

function installFetch() {
  calls = [];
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
  await user.type(screen.getByLabelText("Local repository path"), "/tmp/demo");
  await user.click(screen.getByRole("button", { name: "Ingest" }));
  await screen.findByText("demo");
}

async function ask(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Or type your question"), "why the lock?");
  await user.click(screen.getByRole("button", { name: "Ask the ghost this question" }));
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
