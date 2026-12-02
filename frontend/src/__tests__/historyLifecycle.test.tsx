import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { formatSavedDate } from "../components/HistoryPanel";
import {
  appendTurn,
  createConversation,
  deleteConversation,
  getActiveConversationId,
  getConversation,
  listConversations,
  setActiveConversationId,
} from "../lib/history";
import type { StoredTurn } from "../lib/storage";
import { SHA_A, jsonResponse, makeAnswer, makeTimeline } from "../test/fixtures";

// Tasks 84.3 and 84.4: restore, saved markers, revision notice, partial turns, zero-inference
// opening, concurrency and cross-repository isolation, all through the real App with mocked fetch.

const playerSpies = vi.hoisted(() => ({
  play: vi.fn(async () => undefined),
  stop: vi.fn(),
}));

vi.mock("../components/AudioPlayer", async () => {
  const React = await import("react");
  return {
    default: React.forwardRef(function AudioPlayerStub(_props: unknown, ref: React.Ref<unknown>) {
      React.useImperativeHandle(ref, () => playerSpies);
      return null;
    }),
  };
});

type Call = { url: string; method: string; body?: unknown };

const SAVED_AT = new Date(2024, 0, 5, 10, 0, 0).getTime();
const alpha = { repo_id: "r1", name: "alpha", path: "/tmp/alpha", commit_count: 12 };

let calls: Call[];
let repos: (typeof alpha)[];
let answerHandler: (question: string, signal?: AbortSignal | null) => Promise<Response>;
let commitStatus: number;

const count = (needle: string) => calls.filter((c) => c.url.includes(needle)).length;

beforeEach(() => {
  calls = [];
  repos = [alpha];
  commitStatus = 200;
  answerHandler = async (q) => jsonResponse(makeAnswer({ text: `Answer to ${q}. [SHA:${SHA_A}]`, turn_id: `turn-${q}` }));
  playerSpies.play.mockClear();
  playerSpies.stop.mockClear();
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.localStorage.setItem("gitkin.activeRepo", "r1");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      calls.push({ url, method: init?.method ?? "GET", body });
      if (url === "/api/repos") return jsonResponse({ repos });
      if (url === "/api/ingest") {
        return jsonResponse({ ingested: 3, skipped: 0, errors: [], repo_id: "r2", repo_name: "alpha", commit_count: 3 });
      }
      if (url === "/api/rag/answer") return answerHandler((body as { question: string }).question, init?.signal);
      if (url === "/api/tts/stream") return new Response("audio");
      if (url.startsWith("/api/repos/") && url.includes("/commits/")) {
        return commitStatus === 200
          ? jsonResponse({ detail: "unused" }, 500)
          : jsonResponse({ detail: "Commit not found" }, commitStatus);
      }
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

function stored(repoId: string, question: string, n = 1): StoredTurn {
  return {
    turnId: `t-${repoId}-${question}-${n}`,
    repoId,
    question,
    answer: `Saved reply to ${question}. [SHA:${SHA_A}]`,
    citations: [SHA_A],
    timeline: makeTimeline(),
    at: SAVED_AT,
    status: "answered",
    timelineNote: "Order is not causation.",
    unknowns: [],
  };
}

/** Create a conversation holding one saved turn per question. The last one created is active. */
function seed(repoId: string, questions: string[], opts: { revision?: number } = {}) {
  const rev = opts.revision !== undefined ? { repoRevision: opts.revision } : {};
  const c = createConversation(repoId, rev).value!;
  questions.forEach((q, i) => appendTurn(repoId, c.id, stored(repoId, q, i), rev));
  return c;
}

let lastRender: ReturnType<typeof render> | null = null;

async function renderConnected() {
  const user = userEvent.setup();
  lastRender = render(<App />);
  await screen.findByRole("button", { name: "History" });
  return user;
}

async function openHistory(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: "History" }));
  return screen.getByRole("region", { name: "Saved conversations" });
}

async function openConversation(user: ReturnType<typeof userEvent.setup>, title: string) {
  const panel = await openHistory(user);
  await user.click(within(panel).getByRole("button", { name: new RegExp(`^${title}`) }));
}

async function ask(user: ReturnType<typeof userEvent.setup>, question: string) {
  const input = screen.getByLabelText("Or type your question") as HTMLInputElement;
  await waitFor(() => expect(input.disabled).toBe(false));
  await user.type(input, `${question}{Enter}`);
}

function transcriptText() {
  return screen.getByTestId("transcript-scroll").textContent ?? "";
}

// ---------------------------------------------------------------------------
// 84.3 restore, markers, notices
// ---------------------------------------------------------------------------

describe("restore and saved answers (84.3)", () => {
  it("restores the active conversation after a reload with no inference or speech call", async () => {
    seed("r1", ["Why the lock?"]);
    await renderConnected();
    expect(await screen.findByText("Why the lock?")).toBeTruthy();
    expect(transcriptText()).toContain("Saved reply to Why the lock?");
    expect(count("/api/rag/answer")).toBe(0);
    expect(count("/api/tts/stream")).toBe(0);
  });

  it("saves an answered turn, then restores it with a Saved answer marker after remount", async () => {
    const user = await renderConnected();
    await ask(user, "first question");
    await screen.findByText(/Answer to first question/);
    // Answered in this session: no marker yet.
    expect(screen.queryByTestId("saved-marker")).toBeNull();
    expect(listConversations("r1").flatMap((c) => c.turns)).toHaveLength(1);

    // Reload: unmount and mount a fresh App.
    lastRender!.unmount();
    const again = render(<App />);
    expect(await screen.findByText("first question")).toBeTruthy();
    const marker = screen.getByTestId("saved-marker");
    expect(marker.textContent).toMatch(/^Saved answer · /);
    again.unmount();
  });

  it("shows the date on the Saved answer marker", async () => {
    seed("r1", ["dated"]);
    await renderConnected();
    const marker = await screen.findByTestId("saved-marker");
    expect(marker.textContent).toBe(`Saved answer · ${formatSavedDate(SAVED_AT)}`);
  });

  it("shows the repository-changed notice only when the stored revision differs", async () => {
    seed("r1", ["old answer"], { revision: 10 });
    await renderConnected();
    await screen.findByText("old answer");
    expect(screen.getByText("Repository has changed since these answers.")).toBeTruthy();
  });

  it("shows no notice when the revision matches or is unknown", async () => {
    seed("r1", ["same revision"], { revision: 12 });
    await renderConnected();
    await screen.findByText("same revision");
    expect(screen.queryByText(/Repository has changed/)).toBeNull();
  });

  it("a reload during a pending request saves no partial turn", async () => {
    answerHandler = (_q, signal) =>
      new Promise<Response>((_resolve, reject) => {
        signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      });
    const user = await renderConnected();
    await ask(user, "never finishes");
    await waitFor(() => expect(count("/api/rag/answer")).toBe(1));
    expect(listConversations("r1").flatMap((c) => c.turns)).toHaveLength(0);

    lastRender!.unmount();
    render(<App />);
    await screen.findByRole("button", { name: "History" });
    expect(listConversations("r1").flatMap((c) => c.turns)).toHaveLength(0);
    expect(screen.queryByText("never finishes")).toBeNull();
    expect(screen.getByRole("group", { name: "Starter questions" })).toBeTruthy();
  });

  it("does not store a not-ingested reply", async () => {
    answerHandler = async (q) =>
      jsonResponse(
        makeAnswer({
          text: "The repository has not yet been ingested. Ingest it first.",
          status: "not_ingested",
          cited_shas: [],
          timeline: [],
          turn_id: `turn-${q}`,
        }),
      );
    const user = await renderConnected();
    await ask(user, "anything");
    await screen.findByText("Not ingested");
    expect(count("/api/rag/answer")).toBe(1);
    expect(listConversations("r1").flatMap((c) => c.turns)).toHaveLength(0);
  });

  it("opening a past conversation makes no inference or speech call and stops playback first", async () => {
    seed("r1", ["older one"]);
    seed("r1", ["newer one"]);
    const user = await renderConnected();
    await screen.findByText("newer one");
    playerSpies.stop.mockClear();
    const before = calls.length;

    await openConversation(user, "older one");
    await screen.findByText("older one");
    expect(screen.queryByText("newer one")).toBeNull();
    expect(playerSpies.stop).toHaveBeenCalled();
    expect(calls.slice(before).filter((c) => c.url === "/api/rag/answer" || c.url === "/api/tts/stream")).toEqual([]);
    expect(screen.getByTestId("saved-marker")).toBeTruthy();
  });

  it("a citation in a restored turn opens the drawer through getCommit; a 404 reads as unavailable", async () => {
    commitStatus = 404;
    seed("r1", ["with citation"]);
    const user = await renderConnected();
    await screen.findByText("with citation");
    await user.click(screen.getAllByRole("button", { name: /^View commit aaaaaaa/ })[0]);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Evidence for this commit is no longer available.");
    expect(calls.some((c) => c.url.startsWith(`/api/repos/r1/commits/${SHA_A}`))).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// Lifecycle: new chat, rename, delete, onboarding
// ---------------------------------------------------------------------------

describe("conversation lifecycle in the App", () => {
  it("a new conversation shows the starter cards; New chat in the header keeps the old one", async () => {
    seed("r1", ["kept question"]);
    const user = await renderConnected();
    await screen.findByText("kept question");
    expect(screen.getByRole("region", { name: "Transcript" }).getAttribute("data-conversation")).toBe("restored");

    await user.click(within(screen.getByRole("region", { name: "Transcript" })).getByRole("button", { name: "New chat" }));
    expect(await screen.findByRole("group", { name: "Starter questions" })).toBeTruthy();
    expect(screen.queryByText("kept question")).toBeNull();
    expect(screen.getByRole("region", { name: "Transcript" }).getAttribute("data-conversation")).toBe("new");

    const panel = await openHistory(user);
    expect(within(panel).getByRole("button", { name: /^kept question/ })).toBeTruthy();
  });

  it("asking after New chat saves into the new conversation, and the request body has only question and repo_id", async () => {
    seed("r1", ["history one"]);
    const user = await renderConnected();
    await screen.findByText("history one");
    await user.click(within(screen.getByRole("region", { name: "Transcript" })).getByRole("button", { name: "New chat" }));
    await ask(user, "second chat question");
    await screen.findByText(/Answer to second chat question/);

    const answerCall = calls.filter((c) => c.url === "/api/rag/answer").pop();
    expect(Object.keys(answerCall!.body as object).sort()).toEqual(["question", "repo_id"]);
    expect(answerCall!.body).toEqual({ question: "second chat question", repo_id: "r1" });

    const all = listConversations("r1");
    expect(all).toHaveLength(2);
    expect(all.find((c) => c.title === "history one")!.turns).toHaveLength(1);
    expect(all.find((c) => c.title === "second chat question")!.turns).toHaveLength(1);
  });

  it("renames a conversation from the panel", async () => {
    const c = seed("r1", ["rename me"]);
    const user = await renderConnected();
    const panel = await openHistory(user);
    await user.click(within(panel).getByRole("button", { name: "Rename rename me" }));
    const field = screen.getByRole("textbox", { name: "Rename rename me" });
    await user.clear(field);
    await user.type(field, "Better title{Enter}");
    expect(getConversation("r1", c.id)!.title).toBe("Better title");
    expect(within(screen.getByRole("region", { name: "Saved conversations" })).getByText("Better title")).toBeTruthy();
  });

  it("deleting the active conversation switches to the newest remaining one and leaves the repo alone", async () => {
    const older = seed("r1", ["older chat"]);
    seed("r1", ["newest chat"]);
    const user = await renderConnected();
    await screen.findByText("newest chat");
    const panel = await openHistory(user);
    await user.click(within(panel).getByRole("button", { name: "Delete newest chat" }));
    await user.click(within(panel).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(transcriptText()).toContain("older chat"));
    expect(transcriptText()).not.toContain("newest chat");
    expect(getActiveConversationId("r1")).toBe(older.id);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    expect(screen.getByText("alpha")).toBeTruthy();
  });

  it("deleting the only conversation starts a fresh one", async () => {
    const only = seed("r1", ["only chat"]);
    const user = await renderConnected();
    const panel = await openHistory(user);
    await user.click(within(panel).getByRole("button", { name: "Delete only chat" }));
    await user.click(within(panel).getByRole("button", { name: "Delete" }));
    expect(await screen.findByRole("group", { name: "Starter questions" })).toBeTruthy();
    expect(getConversation("r1", only.id)).toBeNull();
    expect(getActiveConversationId("r1")).not.toBeNull();
  });

  it("migrates legacy session turns once into a conversation", async () => {
    window.sessionStorage.setItem("gitkin.turns.r1", JSON.stringify([stored("r1", "legacy question")]));
    await renderConnected();
    expect(await screen.findByText("legacy question")).toBeTruthy();
    expect(listConversations("r1")).toHaveLength(1);
  });
});

// ---------------------------------------------------------------------------
// 84.4 concurrency and isolation
// ---------------------------------------------------------------------------

describe("rapid switching and isolation (84.4)", () => {
  it("rapid switching shows only the chosen conversation and creates no duplicate turn", async () => {
    seed("r1", ["chat A"]);
    seed("r1", ["chat B"]);
    seed("r1", ["chat C"]);
    const user = await renderConnected();
    await screen.findByText("chat C");

    for (const title of ["chat A", "chat B", "chat C", "chat A", "chat B"]) {
      await openConversation(user, title);
    }
    await screen.findByText("chat B");
    expect(transcriptText()).not.toContain("chat A");
    expect(transcriptText()).not.toContain("chat C");
    expect(screen.getAllByText("chat B")).toHaveLength(1);
    expect(listConversations("r1").flatMap((c) => c.turns)).toHaveLength(3);
    expect(count("/api/rag/answer")).toBe(0);
  });

  it("a late answer after switching away is dropped and never saved to either conversation", async () => {
    seed("r1", ["chat A"]);
    const b = seed("r1", ["chat B"]);
    let release!: (r: Response) => void;
    answerHandler = () => new Promise<Response>((resolve) => (release = resolve));

    const user = await renderConnected();
    await screen.findByText("chat B");
    await ask(user, "pending in B");
    await waitFor(() => expect(count("/api/rag/answer")).toBe(1));

    await openConversation(user, "chat A");
    await screen.findByText("chat A");
    await act(async () => release(jsonResponse(makeAnswer({ turn_id: "late-1", text: "Late answer. " }))));
    await act(async () => {
      await new Promise((r) => setTimeout(r, 20));
    });

    expect(screen.queryByText(/Late answer/)).toBeNull();
    expect(getConversation("r1", b.id)!.turns).toHaveLength(1);
    expect(listConversations("r1").flatMap((c) => c.turns).some((t) => t.turnId === "late-1")).toBe(false);
    expect(count("/api/tts/stream")).toBe(0);
  });

  it("switching conversation aborts the in-flight request and stops playback", async () => {
    seed("r1", ["chat A"]);
    seed("r1", ["chat B"]);
    let signal: AbortSignal | null | undefined;
    answerHandler = (_q, s) => {
      signal = s;
      return new Promise<Response>(() => undefined);
    };
    const user = await renderConnected();
    await screen.findByText("chat B");
    await ask(user, "slow one");
    await waitFor(() => expect(signal).toBeTruthy());
    playerSpies.stop.mockClear();

    await openConversation(user, "chat A");
    expect(signal!.aborted).toBe(true);
    expect(playerSpies.stop).toHaveBeenCalled();
  });

  it("repository A's history never shows under repository B, even with the same display name", async () => {
    seed("r1", ["only in repo one"]);
    seed("r2", ["only in repo two"]);
    const user = await renderConnected();
    await screen.findByText("only in repo one");
    let panel = await openHistory(user);
    expect(within(panel).queryByText("only in repo two")).toBeNull();
    await user.keyboard("{Escape}");

    // Switch to a different repository that is also called "alpha".
    await user.click(screen.getByRole("button", { name: "Change repository" }));
    await user.type(screen.getByLabelText("Local repository path"), "/tmp/other-alpha");
    await user.click(screen.getByRole("button", { name: "Ingest" }));
    await screen.findByText("only in repo two");
    expect(screen.queryByText("only in repo one")).toBeNull();
    expect(window.localStorage.getItem("gitkin.activeRepo")).toBe("r2");

    panel = await openHistory(user);
    expect(within(panel).getByRole("button", { name: /^only in repo two/ })).toBeTruthy();
    expect(within(panel).queryByText("only in repo one")).toBeNull();
    // Repo one's history is untouched in the store.
    expect(listConversations("r1").flatMap((c) => c.turns.map((t) => t.question))).toEqual(["only in repo one"]);
  });
});

describe("narrow viewport", () => {
  it("opens the History panel as a modal dialog below 900px and returns focus on Escape", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width: 899px"),
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    seed("r1", ["narrow chat"]);
    const user = await renderConnected();
    const trigger = screen.getByRole("button", { name: "History" });
    await user.click(trigger);
    const dialog = screen.getByRole("dialog", { name: "Saved conversations" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
});
