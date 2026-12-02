import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { VOICE_REPLIES_KEY } from "../lib/prefs";
import { SHA_A, SHA_B, jsonResponse, makeAnswer } from "../test/fixtures";

// Task 85.4: Voice Replies toggle (79.2 - 79.4), Copy Answer and Evidence_Summary (80.x), through
// the real App with mocked fetch and a stubbed AudioPlayer.

const playerSpies = vi.hoisted(() => ({
  play: vi.fn<(body: unknown) => Promise<void>>(async () => undefined),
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

const alpha = { repo_id: "r1", name: "alpha", path: "/tmp/alpha", commit_count: 12 };
let urls: string[];
const count = (needle: string) => urls.filter((u) => u.includes(needle)).length;

beforeEach(() => {
  urls = [];
  playerSpies.play.mockReset();
  playerSpies.play.mockImplementation(async () => undefined);
  playerSpies.stop.mockClear();
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.localStorage.setItem("gitkin.activeRepo", "r1");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      urls.push(url);
      if (url === "/api/repos") return jsonResponse({ repos: [alpha] });
      if (url === "/api/rag/answer") return jsonResponse(makeAnswer());
      if (url === "/api/tts/stream") return new Response("audio");
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

const toggle = () => screen.getByRole("switch", { name: "Voice replies" });

async function renderReady() {
  const user = userEvent.setup();
  render(<App />);
  const input = (await screen.findByLabelText("Or type your question")) as HTMLInputElement;
  await waitFor(() => expect(input.disabled).toBe(false));
  return user;
}

async function ask(user: ReturnType<typeof userEvent.setup>, q = "why?") {
  const input = screen.getByLabelText("Or type your question") as HTMLInputElement;
  await waitFor(() => expect(input.disabled).toBe(false));
  await user.type(input, `${q}{Enter}`);
  await screen.findByLabelText("Kin response");
}

describe("Voice Replies toggle", () => {
  it("is a switch, on by default, and toggles with Space and Enter", async () => {
    const user = await renderReady();
    expect(toggle().getAttribute("aria-checked")).toBe("true");
    toggle().focus();
    await user.keyboard(" ");
    expect(toggle().getAttribute("aria-checked")).toBe("false");
    await user.keyboard("{Enter}");
    expect(toggle().getAttribute("aria-checked")).toBe("true");
  });

  it("with the toggle off, an answer makes no /tts/stream call, idles, and shows no notice", async () => {
    const user = await renderReady();
    await user.click(toggle());
    await ask(user);
    await waitFor(() => expect(document.querySelector('.status-indicator[data-status="idle"]')).not.toBeNull());
    expect(count("/api/tts/stream")).toBe(0);
    expect(playerSpies.play).not.toHaveBeenCalled();
    expect(screen.queryByText(/shown as text only/)).toBeNull();
    expect(screen.getByLabelText("Kin response").textContent).toContain("I added the lock.");
  });

  it("with the toggle on, an answer is spoken", async () => {
    const user = await renderReady();
    await ask(user);
    await waitFor(() => expect(count("/api/tts/stream")).toBe(1));
    expect(playerSpies.play).toHaveBeenCalledTimes(1);
  });

  it("manual Replay still speaks when the toggle is off", async () => {
    const user = await renderReady();
    await user.click(toggle());
    await ask(user);
    await waitFor(() => expect(document.querySelector('.status-indicator[data-status="idle"]')).not.toBeNull());
    expect(count("/api/tts/stream")).toBe(0);
    await user.click(screen.getByRole("button", { name: "Replay Kin's answer" }));
    await waitFor(() => expect(count("/api/tts/stream")).toBe(1));
    expect(playerSpies.play).toHaveBeenCalledTimes(1);
  });

  it("turning it off during playback stops the player and keeps the answer", async () => {
    playerSpies.play.mockImplementation(() => new Promise<void>(() => undefined));
    const user = await renderReady();
    await ask(user);
    await waitFor(() => expect(document.querySelector('.status-indicator[data-status="speaking"]')).not.toBeNull());
    playerSpies.stop.mockClear();
    await user.click(toggle());
    expect(playerSpies.stop).toHaveBeenCalled();
    expect(toggle().getAttribute("aria-checked")).toBe("false");
    await waitFor(() => expect(document.querySelector('.status-indicator[data-status="idle"]')).not.toBeNull());
    expect(screen.getByLabelText("Kin response").textContent).toContain("I added the lock.");
  });

  it("persists across a reload", async () => {
    const user = await renderReady();
    await user.click(toggle());
    expect(window.localStorage.getItem(VOICE_REPLIES_KEY)).toBe("false");
    document.body.innerHTML = "";
    await renderReady();
    expect(toggle().getAttribute("aria-checked")).toBe("false");
  });

  it("a corrupt saved value reads as on", async () => {
    window.localStorage.setItem(VOICE_REPLIES_KEY, "{not json");
    await renderReady();
    expect(toggle().getAttribute("aria-checked")).toBe("true");
  });
});

describe("Copy Answer and Evidence_Summary", () => {
  it("shows the number of unique cited commits", async () => {
    const user = await renderReady();
    await ask(user);
    expect(screen.getByTestId("evidence-summary").textContent).toBe("1 commit cited");
  });

  it("uses the plural for several commits", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/repos") return jsonResponse({ repos: [alpha] });
        if (url === "/api/rag/answer") {
          return jsonResponse(makeAnswer({ cited_shas: [SHA_A, SHA_B], text: `a [SHA:${SHA_A}] b [SHA:${SHA_B}]` }));
        }
        return new Response("audio");
      }),
    );
    const user = await renderReady();
    await ask(user);
    expect(screen.getByTestId("evidence-summary").textContent).toBe("2 commits cited");
  });

  it("hides the summary when nothing is cited", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/repos") return jsonResponse({ repos: [alpha] });
        if (url === "/api/rag/answer") {
          return jsonResponse(makeAnswer({ status: "unknown", cited_shas: [], text: "No evidence.", timeline: [] }));
        }
        return new Response("audio");
      }),
    );
    const user = await renderReady();
    await ask(user);
    expect(screen.queryByTestId("evidence-summary")).toBeNull();
  });

  it("Copy writes the plain text, confirms with a polite message, and the message clears", async () => {
    const user = await renderReady();
    await ask(user);
    const status = screen.getByTestId("copy-status");
    expect(status.getAttribute("aria-live")).toBe("polite");
    await user.click(screen.getByRole("button", { name: "Copy Kin's answer" }));
    await waitFor(() => expect(status.textContent).toBe("Copied"));
    // userEvent.setup() installs a working clipboard stub on navigator.
    const copied = await navigator.clipboard.readText();
    expect(copied).toContain("I added the lock. (aaaaaaa)");
    expect(copied).toContain("Cited commits:");
    expect(copied).toContain("Unknowns:");
    expect(copied).not.toContain("[SHA:");
    await waitFor(() => expect(status.textContent).toBe(""), { timeout: 3500 });
    expect(urls.filter((u) => u === "/api/rag/answer")).toHaveLength(1);
  });
});
