import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse } from "../test/fixtures";

type IngestHandler = (init: RequestInit | undefined) => Response | Promise<Response>;

let ingestHandler: IngestHandler;
let signals: AbortSignal[];

const okBody = { ingested: 3, skipped: 2, errors: [], repo_id: "r1", repo_name: "demo", commit_count: 5 };

/** A promise-based ingest response the test resolves by hand. */
function deferred() {
  let resolve!: (r: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

/** Rejects with an AbortError when the request signal aborts, like real fetch. */
function hangUntilAborted(init: RequestInit | undefined): Promise<Response> {
  return new Promise((_, reject) => {
    init?.signal?.addEventListener("abort", () =>
      reject(new DOMException("The operation was aborted.", "AbortError")),
    );
  });
}

beforeEach(() => {
  signals = [];
  ingestHandler = () => jsonResponse(okBody);
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/repos") return jsonResponse({ repos: [] });
      if (url === "/api/ingest") {
        if (init?.signal) signals.push(init.signal);
        return ingestHandler(init);
      }
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.useRealTimers();
});

async function submit(user: ReturnType<typeof userEvent.setup>, path = "/tmp/demo") {
  const change = screen.queryByRole("button", { name: "Change repository" });
  if (change) await user.click(change);
  const input = screen.getByLabelText("Local repository path");
  await user.clear(input);
  await user.type(input, path);
  await user.click(screen.getByRole("button", { name: "Ingest" }));
}

const panel = () => screen.getByRole("region", { name: "Ingest repository" });
const live = () => screen.getByTestId("ingest-live");

describe("IngestPanel phases", () => {
  it("goes Validating path, then Indexing commits, then Done with the commit count", async () => {
    const d = deferred();
    ingestHandler = () => d.promise;
    const user = userEvent.setup();
    render(<App />);
    await submit(user);

    expect(within(panel()).getAllByText(/Validating path…/).length).toBeGreaterThan(0);
    await waitFor(() => expect(within(panel()).getAllByText(/Indexing commits…/).length).toBeGreaterThan(0));
    expect(within(panel()).queryByText(/Validating path…/)).toBeNull();

    d.resolve(jsonResponse(okBody));
    await waitFor(() => expect(live().textContent).toBe("Done. 5 commits indexed."));
  });

  it("shows a singular commit count", async () => {
    ingestHandler = () => jsonResponse({ ...okBody, ingested: 1, skipped: 0, commit_count: 1 });
    const user = userEvent.setup();
    render(<App />);
    await submit(user);
    await waitFor(() => expect(live().textContent).toBe("Done. 1 commit indexed."));
  });

  it("increments the elapsed counter while the request is in flight", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const d = deferred();
    ingestHandler = () => d.promise;
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<App />);
    await submit(user);

    expect(within(panel()).getByText("0s elapsed")).toBeTruthy();
    await vi.advanceTimersByTimeAsync(1000);
    await waitFor(() => expect(within(panel()).getByText("1s elapsed")).toBeTruthy());
    await vi.advanceTimersByTimeAsync(2000);
    await waitFor(() => expect(within(panel()).getByText("3s elapsed")).toBeTruthy());

    d.resolve(jsonResponse(okBody));
    await waitFor(() => expect(within(panel()).queryByText(/s elapsed/)).toBeNull());
  });
});

describe("IngestPanel error mapping", () => {
  const notUsable = /That path is not usable/;
  const notGit = /not a Git repository/;
  const outside = /outside the locations this server may read/;
  const upstream = /server or its commit store had a problem/;

  const cases: [string, () => Response | Promise<Response>, RegExp][] = [
    ["400 not a valid Git repository", () => jsonResponse({ detail: "Not a valid Git repository: X" }, 400), notGit],
    [
      "403 outside allowed roots",
      () => jsonResponse({ detail: "repo_path is outside the allowed repository roots" }, 403),
      outside,
    ],
    [
      "400 outside allowed roots",
      () => jsonResponse({ detail: "repo_path is outside the allowed repository roots" }, 400),
      outside,
    ],
    ["400 repo_path is required", () => jsonResponse({ detail: "repo_path is required" }, 400), notUsable],
    ["500 server error", () => jsonResponse({ detail: "commit store down" }, 500), upstream],
    ["network error", () => Promise.reject(new TypeError("Failed to fetch")), upstream],
  ];

  it.each(cases)("shows the mapped alert for %s", async (_name, handler, expected) => {
    ingestHandler = handler;
    const user = userEvent.setup();
    render(<App />);
    await submit(user);

    const alert = await within(panel()).findByRole("alert");
    expect(alert.textContent).toMatch(expected);
    // The live region stays quiet for errors; the alert announces itself.
    expect(live().textContent).toBe("");
    expect(screen.getByText("Ingest failed")).toBeTruthy();
  });
});

describe("IngestPanel live region", () => {
  it("is a polite status region carrying the phase text", async () => {
    const d = deferred();
    ingestHandler = () => d.promise;
    const user = userEvent.setup();
    render(<App />);
    await submit(user);

    const region = live();
    expect(region.getAttribute("role")).toBe("status");
    expect(region.getAttribute("aria-live")).toBe("polite");
    expect(region.textContent).toMatch(/Validating path…/);
    await waitFor(() => expect(region.textContent).toMatch(/Indexing commits…/));

    d.resolve(jsonResponse(okBody));
    await waitFor(() => expect(region.textContent).toMatch(/Done\. 5 commits indexed\./));
  });
});

describe("IngestPanel cancel", () => {
  it("aborts the request, shows the cancelled state and keeps the previous repo", async () => {
    const user = userEvent.setup();
    render(<App />);

    // First, a successful ingest establishes the previous repo.
    await submit(user, "/tmp/demo");
    await screen.findByText("demo");
    await waitFor(() => expect(live().textContent).toMatch(/Done/));

    // Second ingest hangs until aborted.
    ingestHandler = hangUntilAborted;
    await submit(user, "/tmp/other");
    const cancel = await screen.findByRole("button", { name: "Cancel" });
    expect(screen.getByText("Ingesting…")).toBeTruthy();
    const signal = signals[signals.length - 1];
    expect(signal.aborted).toBe(false);

    await user.click(cancel);

    await waitFor(() => expect(signal.aborted).toBe(true));
    await waitFor(() => expect(within(panel()).getAllByText(/^Cancelled\./).length).toBeGreaterThan(0));
    expect(within(panel()).queryByRole("alert")).toBeNull();
    expect(within(panel()).queryByRole("button", { name: "Cancel" })).toBeNull();
    // The previous repo state is back.
    expect(screen.queryByText("Ingesting…")).toBeNull();
    expect(screen.queryByText("Ingest failed")).toBeNull();
    expect(screen.getByText("demo")).toBeTruthy();
    expect(window.localStorage.getItem("gitkin.activeRepo")).toBe("r1");
    expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(false);
  });
});

describe("IngestPanel progress has no percentage", () => {
  it("never shows a % in the progress UI or live region", async () => {
    const d = deferred();
    ingestHandler = () => d.promise;
    const user = userEvent.setup();
    render(<App />);
    await submit(user);

    await waitFor(() => expect(live().textContent).toMatch(/Indexing commits…/));
    expect(panel().textContent).not.toContain("%");
    expect(screen.queryByRole("progressbar")).toBeNull();

    d.resolve(jsonResponse(okBody));
    await waitFor(() => expect(live().textContent).toMatch(/Done/));
    expect(panel().textContent).not.toContain("%");
  });
});
