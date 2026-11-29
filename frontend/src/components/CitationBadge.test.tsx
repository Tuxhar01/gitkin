import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import CitationBadge from "./CitationBadge";
import { SHA_A } from "../test/fixtures";

describe("CitationBadge", () => {
  it("with onActivate: opens via the badge button and keeps the aria-labels", async () => {
    const onActivate = vi.fn();
    const user = userEvent.setup();
    render(<CitationBadge sha={SHA_A} onActivate={onActivate} />);

    const open = screen.getByRole("button", { name: "View commit aaaaaaa" });
    expect(open.textContent).toBe("SHA:aaaaaaa");
    expect(open.getAttribute("aria-haspopup")).toBe("dialog");
    expect(screen.getByRole("button", { name: "Commit aaaaaaa. Copy full SHA" })).toBeTruthy();

    await user.click(open);
    expect(onActivate).toHaveBeenCalledWith(SHA_A);
  });

  it("with onActivate: the copy button copies the full SHA and does not activate", async () => {
    const onActivate = vi.fn();
    const user = userEvent.setup(); // installs a clipboard stub on navigator
    render(<CitationBadge sha={SHA_A} onActivate={onActivate} />);
    await user.click(screen.getByRole("button", { name: "Commit aaaaaaa. Copy full SHA" }));
    expect(await navigator.clipboard.readText()).toBe(SHA_A);
    expect(onActivate).not.toHaveBeenCalled();
  });

  it("links to the commit when only repoBaseUrl is set", () => {
    render(<CitationBadge sha={SHA_A} repoBaseUrl="https://example.com/o/r" />);
    const link = screen.getByRole("link", { name: "View commit aaaaaaa" });
    expect(link.getAttribute("href")).toBe(`https://example.com/o/r/commit/${SHA_A}`);
  });

  it("falls back to a copy button without repoBaseUrl or onActivate", async () => {
    const user = userEvent.setup();
    render(<CitationBadge sha={SHA_A} />);
    const copy = screen.getByRole("button", { name: "Commit aaaaaaa. Copy full SHA" });
    await user.click(copy);
    expect(await navigator.clipboard.readText()).toBe(SHA_A);
  });
});
