import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse } from "../test/fixtures";

/**
 * Phase 13, task 78: reproduction of the restored-repository inconsistency.
 *
 * A repository restored from `gitkin.activeRepo` (validated against GET /api/repos)
 * should look like a freshly ingested one (Requirement 68). Each `it.fails` below
 * asserts the DESIRED behaviour and fails against current code. Task 79 flips
 * them to plain `it` once the fix lands.
 */

const repo = { repo_id: "r1", name: "alpha", path: "/tmp/alpha", commit_count: 12 };

let reposResponse: () => Promise<Response>;
let calls: { url: string; method: string }[];

beforeEach(() => {
  calls = [];
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
  reposResponse = async () => jsonResponse({ repos: [repo] });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, method: init?.method ?? "GET" });
      if (url === "/api/repos") return reposResponse();
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

async function renderRestored() {
  render(<App />);
  // The pill shows the repository name once validation resolves.
  await within(screen.getByRole("banner")).findByText("alpha");
  return screen.getByRole("region", { name: "Ingest repository" });
}

describe("restored repository (control: behaviour that is already right)", () => {
  it("shows the pill, enables the composer and shows starter questions when there are no turns", async () => {
    await renderRestored();
    expect(screen.getByText("12 commits")).toBeTruthy();
    await waitFor(() =>
      expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(false),
    );
    expect(screen.getByRole("group", { name: "Starter questions" })).toBeTruthy();
    expect(screen.getByText("Technology Stack")).toBeTruthy();
  });
});

describe("restored repository inconsistencies (fixed in task 79)", () => {
  // Finding 1: IngestPanel heading is static (App.tsx:390) and ignores `repo`.
  it("Ingest_Panel shows no onboarding or 'Step 1' while a repository is connected", async () => {
    const panel = await renderRestored();
    expect(within(panel).queryByText(/Step 1/)).toBeNull();
  });

  // Finding 2: the summary and Details exist only in IngestPanel's local `feedback`
  // state, set by handleSubmit (App.tsx:360). A restore never sets it.
  it("shows the Repo_Summary (name and commit count) in the panel after a restore", async () => {
    const panel = await renderRestored();
    expect(within(panel).getByText("alpha · 12 commits")).toBeTruthy();
    expect(within(panel).getByRole("button", { name: "Details" })).toBeTruthy();
  });

  // Finding 3: there is no Change_Action; the path input stays visible and empty.
  it("shows a Change repository action instead of an empty path input", async () => {
    const panel = await renderRestored();
    expect(within(panel).getByRole("button", { name: /Change repository/i })).toBeTruthy();
    expect(within(panel).queryByLabelText("Local repository path")).toBeNull();
  });

  // Finding 4: the empty state text is static (App.tsx:755) and tells a connected
  // user to ingest.
  it("empty state does not tell a connected user to ingest a repository", async () => {
    await renderRestored();
    expect(screen.queryByText(/Ingest a repository in step 1/)).toBeNull();
  });

  // Finding 5: the pill (from `repo` state) and the panel (static) disagree.
  it("the pill and the panel agree: connected pill means no onboarding copy", async () => {
    const panel = await renderRestored();
    const pillSaysConnected = within(screen.getByRole("banner")).queryByText("alpha") !== null;
    const panelSaysOnboarding = within(panel).queryByText(/Step 1/) !== null;
    expect(pillSaysConnected && panelSaysOnboarding).toBe(false);
  });

  // Finding 6: the initial state is { kind: "unknown" } (App.tsx:514), which the pill
  // and the panel render exactly like "no repository" until GET /repos resolves.
  // Task 79 decides the neutral wording; this test only requires that the
  // "Awaiting repository" / onboarding view is not painted while a saved repo is validated.
  it("does not flash the no-repository view while the saved repo is being validated", async () => {
    let release: (r: Response) => void = () => undefined;
    reposResponse = () => new Promise<Response>((resolve) => { release = resolve; });
    render(<App />);
    await waitFor(() => expect(calls.some((c) => c.url === "/api/repos")).toBe(true));
    expect(screen.queryByText("Awaiting repository")).toBeNull();
    expect(screen.queryByText(/Step 1/)).toBeNull();
    release(jsonResponse({ repos: [repo] }));
  });

  // Requirement 68.3 guard, passes today: no DELETE is ever sent by a restore.
  it("sends no DELETE request on restore", async () => {
    await renderRestored();
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  });
});
