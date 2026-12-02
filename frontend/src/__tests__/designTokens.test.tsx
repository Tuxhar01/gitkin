import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import StatusIndicator, { type StatusState } from "../components/StatusIndicator";
import { jsonResponse } from "../test/fixtures";

/** Phase 14, task 82 (Requirements 75, 76.1): tokens, themed scrollbars, voice card cleanup. */

const css = (rel: string) => readFileSync(resolve(__dirname, "..", rel), "utf8");
const repo = { repo_id: "r1", name: "alpha", path: "/tmp/alpha", commit_count: 12 };

let repos: unknown[];

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  repos = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      if (String(input) === "/api/repos") return jsonResponse({ repos });
      return jsonResponse({ detail: "unexpected" }, 404);
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("motion and design tokens in style.css", () => {
  const source = css("style.css");

  it("defines the duration and easing tokens", () => {
    expect(source).toMatch(/--dur-fast:\s*120ms/);
    expect(source).toMatch(/--dur-std:\s*200ms/);
    expect(source).toMatch(/--dur-enter:\s*320ms/);
    expect(source).toMatch(/--dur-workspace:\s*420ms/);
    expect(source).toMatch(/--ease-standard:\s*cubic-bezier\(0\.2,\s*0,\s*0,\s*1\)/);
    expect(source).toMatch(/--ease-out:\s*cubic-bezier\(0\.16,\s*1,\s*0\.3,\s*1\)/);
    expect(source).toMatch(/--ease-in:\s*cubic-bezier\(0\.4,\s*0,\s*1,\s*1\)/);
  });

  it("defines surface, border, radius and focus tokens", () => {
    for (const name of ["--surface-0", "--surface-1", "--surface-2", "--surface-3", "--border-subtle", "--border-strong", "--radius-sm", "--radius-md", "--radius-lg", "--radius-pill", "--focus-ring"]) {
      expect(source, name).toContain(`${name}:`);
    }
  });

  it("zeroes every --dur-* token under prefers-reduced-motion", () => {
    const block = source.slice(source.indexOf("@media (prefers-reduced-motion: reduce)"));
    for (const name of ["fast", "std", "enter", "workspace"]) {
      expect(block).toMatch(new RegExp(`--dur-${name}:\\s*0ms`));
    }
  });

  it("defines the themed scrollbar rules", () => {
    expect(source).toMatch(/\.gk-scroll\s*\{[^}]*scrollbar-width:\s*thin/);
    expect(source).toMatch(/scrollbar-color:\s*var\(--scroll-thumb\)\s*transparent/);
    expect(source).toMatch(/--scroll-thumb:\s*rgba\(161,\s*138,\s*226,\s*0\.28\)/);
    expect(source).toContain(".gk-scroll::-webkit-scrollbar-thumb:hover");
  });
});

describe("workspace cleanup", () => {
  it("applies the scrollbar class to the transcript and the workspace rail", async () => {
    const { container } = render(<App />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.getByTestId("transcript-scroll").classList.contains("gk-scroll")).toBe(true);
    expect(container.querySelector(".workspace__rail")?.classList.contains("gk-scroll")).toBe(true);
  });

  it("labels the voice card 'Voice companion' and keeps numbering only before a repository is connected", async () => {
    const { container } = render(<App />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    const voice = screen.getByRole("region", { name: "Voice chat" });
    expect(within(voice).getByRole("heading", { name: "Voice companion" })).toBeTruthy();
    expect(screen.queryByText("Ask out loud")).toBeNull();
    // none state: both step badges exist
    expect(container.querySelectorAll(".card__step")).toHaveLength(2);
  });

  it("shows no '02' badge once a repository is connected", async () => {
    repos = [repo];
    window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
    const { container } = render(<App />);
    await within(screen.getByRole("banner")).findByText("alpha");
    expect(container.querySelectorAll(".card__step")).toHaveLength(0);
    expect(screen.queryByText("02")).toBeNull();
    expect(screen.queryByText("01")).toBeNull();
  });

  it("marks the Details region as a themed scroll container", async () => {
    repos = [repo];
    window.localStorage.setItem("gitkin.activeRepo", repo.repo_id);
    const { container } = render(<App />);
    await within(screen.getByRole("banner")).findByText("alpha");
    expect(container.querySelector(".ingest-details")?.classList.contains("gk-scroll")).toBe(true);
  });
});

describe("StatusIndicator", () => {
  it("draws no icon and no dot while idle", () => {
    const { container } = render(<StatusIndicator status="idle" />);
    expect(screen.getByText("Kin is ready")).toBeTruthy();
    expect(container.querySelector(".status-indicator__dot")).toBeNull();
    expect(container.querySelector("svg")).toBeNull();
  });

  it.each(["listening", "transcribing", "investigating", "speaking", "error"] as StatusState[])(
    "keeps the %s icon",
    (status) => {
      const { container } = render(<StatusIndicator status={status} />);
      expect(container.querySelector(".status-indicator__dot svg")).not.toBeNull();
    },
  );
});
