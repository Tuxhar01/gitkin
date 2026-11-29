import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { jsonResponse } from "../test/fixtures";

describe("Skip_Link", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input) === "/api/repos") return jsonResponse({ repos: [] });
        return jsonResponse({ detail: "unexpected" }, 404);
      }),
    );
  });

  it("is the first tabbable element and targets #main", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.tab();
    const link = screen.getByRole("link", { name: "Skip to main content" });
    expect(document.activeElement).toBe(link);
    expect(link.getAttribute("href")).toBe("#main");
  });

  it("has a focusable #main target with tabIndex -1", () => {
    const { container } = render(<App />);
    const main = container.querySelector("#main") as HTMLElement | null;
    expect(main).not.toBeNull();
    expect(main!.tabIndex).toBe(-1);
  });
});
