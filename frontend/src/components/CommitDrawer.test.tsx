import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import CommitDrawer from "./CommitDrawer";
import { SHA_A, jsonResponse, makeCommit } from "../test/fixtures";

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>open drawer</button>
      <CommitDrawer open={open} repoId="r1" sha={SHA_A} turnId="turn-1" onClose={() => setOpen(false)} />
    </>
  );
}

function mockCommit(detail = makeCommit()) {
  const fetchMock = vi.fn(async () => jsonResponse(detail));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

async function openDrawer() {
  const user = userEvent.setup();
  const trigger = screen.getByRole("button", { name: "open drawer" });
  await user.click(trigger);
  const dialog = screen.getByRole("dialog");
  await screen.findByText("Full commit context");
  return { user, trigger, dialog };
}

describe("CommitDrawer", () => {
  it("fetches the commit with the turn id", async () => {
    const fetchMock = mockCommit();
    render(<Harness />);
    await openDrawer();
    const url = String((fetchMock.mock.calls[0] as unknown[])[0]);
    expect(url).toBe(`/api/repos/r1/commits/${SHA_A}?turn_id=turn-1`);
  });

  it("moves focus into the dialog on open", async () => {
    mockCommit();
    render(<Harness />);
    const { dialog } = await openDrawer();
    expect(dialog.contains(document.activeElement)).toBe(true);
  });

  it("traps Tab and Shift+Tab inside the dialog", async () => {
    mockCommit();
    render(<Harness />);
    const { user, dialog } = await openDrawer();
    const buttons = within(dialog).getAllByRole("button");
    const first = buttons[0];
    const last = buttons[buttons.length - 1];

    last.focus();
    await user.tab();
    expect(document.activeElement).toBe(first);

    await user.tab({ shift: true });
    expect(document.activeElement).toBe(last);

    // Many presses never leave the dialog.
    for (let i = 0; i < 6; i++) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
  });

  it("closes on Escape and restores focus to the trigger", async () => {
    mockCommit();
    render(<Harness />);
    const { user, trigger } = await openDrawer();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("renders HTML-like diff text as text, not elements", async () => {
    mockCommit(
      makeCommit({ message: "<script>alert(2)</script>", author: "<b>mallory</b>" }),
    );
    render(<Harness />);
    const { dialog } = await openDrawer();
    expect(dialog.querySelector("img")).toBeNull();
    expect(dialog.querySelector("script")).toBeNull();
    expect(dialog.querySelector("b")).toBeNull();
    expect(dialog.textContent).toContain("<img src=x onerror=alert(1)>");
    expect(dialog.textContent).toContain("<script>alert(2)</script>");
  });

  it("renders highlighted lines as <mark>", async () => {
    mockCommit();
    render(<Harness />);
    const { dialog } = await openDrawer();
    const marks = dialog.querySelectorAll("mark");
    expect(marks).toHaveLength(1);
    expect(marks[0].textContent).toBe("+<img src=x onerror=alert(1)>");
  });

  it("shows answer evidence separately from the full commit", async () => {
    mockCommit();
    render(<Harness />);
    await openDrawer();
    const evidence = screen.getByRole("region", { name: "Evidence used in this answer" });
    const context = screen.getByRole("region", { name: "Full commit context" });

    expect(evidence.textContent).toContain("EVIDENCE-EXCERPT");
    expect(evidence.textContent).toContain("Cited in the answer");
    expect(evidence.textContent).not.toContain("Full message body");
    expect(evidence.textContent).not.toContain("old line");

    expect(context.textContent).toContain("Full message body");
    expect(context.textContent).toContain("old line");
    expect(context.textContent).not.toContain("EVIDENCE-EXCERPT");
  });

  it("shows a message when there is no answer evidence", async () => {
    mockCommit(makeCommit({ evidence: null }));
    render(<Harness />);
    await openDrawer();
    expect(screen.getByText("No answer evidence for this turn.")).toBeTruthy();
  });

  it("shows an error when the commit cannot be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ detail: "Commit not found" }, 404)));
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "open drawer" }));
    const alert = await screen.findByRole("alert");
    // A 404 maps to friendly copy; the raw server text is not shown.
    expect(alert.textContent).toBe("Evidence for this commit is no longer available.");
  });
});
