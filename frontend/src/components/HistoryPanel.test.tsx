import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import HistoryPanel, { groupConversations, relativeTime } from "./HistoryPanel";
import type { Conversation } from "../lib/history";

const NOW = new Date(2025, 5, 15, 14, 0, 0).getTime();
const HOUR = 3_600_000;
const DAY = 24 * HOUR;

function conv(id: string, title: string, updatedAt: number): Conversation {
  return { id, repoId: "r1", title, createdAt: updatedAt, updatedAt, turns: [] };
}

const LIST = [
  conv("old", "Old question about CI", NOW - 5 * DAY),
  conv("today1", "Why did retries change", NOW - 2 * HOUR),
  conv("yest", "Who owns the parser", NOW - DAY),
  conv("today2", "Newest chat", NOW - 5 * 60_000),
];

interface HarnessProps {
  list?: Conversation[];
  activeId?: string | null;
  drawer?: boolean;
  onSelect?: (id: string) => void;
  onNewChat?: () => void;
  onRename?: (id: string, title: string) => void;
  onDelete?: (id: string) => void;
}

function Harness({
  list = LIST,
  activeId = "today1",
  drawer = false,
  onSelect = () => undefined,
  onNewChat = () => undefined,
  onRename = () => undefined,
  onDelete = () => undefined,
}: HarnessProps) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" aria-expanded={open} onClick={() => setOpen(true)}>
        History
      </button>
      <HistoryPanel
        open={open}
        drawer={drawer}
        conversations={list}
        activeId={activeId}
        now={NOW}
        onSelect={onSelect}
        onNewChat={onNewChat}
        onRename={onRename}
        onDelete={onDelete}
        onClose={() => setOpen(false)}
      />
    </>
  );
}

async function openPanel(props: HarnessProps = {}) {
  const user = userEvent.setup();
  render(<Harness {...props} />);
  const trigger = screen.getByRole("button", { name: "History" });
  await user.click(trigger);
  return { user, trigger };
}

describe("groupConversations / relativeTime", () => {
  it("groups by calendar day, newest first, omitting empty groups", () => {
    const groups = groupConversations(LIST, NOW);
    expect(groups.map((g) => g.name)).toEqual(["Today", "Yesterday", "Earlier"]);
    expect(groups[0].items.map((c) => c.id)).toEqual(["today2", "today1"]);
    expect(groupConversations([LIST[0]], NOW).map((g) => g.name)).toEqual(["Earlier"]);
  });

  it("formats recent times relatively", () => {
    expect(relativeTime(NOW - 10_000, NOW)).toBe("just now");
    expect(relativeTime(NOW - 5 * 60_000, NOW)).toBe("5 min ago");
    expect(relativeTime(NOW - 2 * HOUR, NOW)).toBe("2 h ago");
  });
});

describe("HistoryPanel", () => {
  it("opens and closes with the Close button and sets aria-expanded", async () => {
    const { user, trigger } = await openPanel();
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    const panel = screen.getByRole("region", { name: "Saved conversations" });
    await user.click(within(panel).getByRole("button", { name: "Close saved conversations" }));
    expect(screen.queryByRole("region", { name: "Saved conversations" })).toBeNull();
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
  });

  it("shows Today, Yesterday and Earlier groups with relative times and the privacy note", async () => {
    await openPanel();
    for (const name of ["Today", "Yesterday", "Earlier"]) {
      expect(screen.getByRole("region", { name })).toBeTruthy();
    }
    const today = screen.getByRole("region", { name: "Today" });
    const titles = within(today)
      .getAllByRole("button", { name: /ago|just now/ })
      .map((b) => b.querySelector(".history-panel__item-title")?.textContent);
    expect(titles).toEqual(["Newest chat", "Why did retries change"]);
    expect(screen.getByText("5 min ago")).toBeTruthy();
    expect(screen.getByText("Saved in this browser only. Contains repository-derived text.")).toBeTruthy();
  });

  it("marks only the active conversation with aria-current", async () => {
    await openPanel({ activeId: "yest" });
    const current = screen.getAllByRole("button").filter((b) => b.getAttribute("aria-current") === "true");
    expect(current).toHaveLength(1);
    expect(current[0].textContent).toContain("Who owns the parser");
  });

  it("selects a conversation, closes the panel and returns focus to the trigger", async () => {
    const onSelect = vi.fn();
    const { user, trigger } = await openPanel({ onSelect });
    await user.click(screen.getByRole("button", { name: /^Who owns the parser/ }));
    expect(onSelect).toHaveBeenCalledWith("yest");
    expect(screen.queryByRole("region", { name: "Saved conversations" })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("New chat calls onNewChat and closes", async () => {
    const onNewChat = vi.fn();
    const { user } = await openPanel({ onNewChat });
    await user.click(screen.getByRole("button", { name: "New chat" }));
    expect(onNewChat).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("region", { name: "Saved conversations" })).toBeNull();
  });

  it("shows the empty state with no conversations and no filter box", async () => {
    await openPanel({ list: [] });
    expect(screen.getByText(/No saved conversations yet/)).toBeTruthy();
    expect(screen.queryByLabelText("Filter conversations")).toBeNull();
  });

  it("renames inline: Enter saves, Escape cancels without closing the panel", async () => {
    const onRename = vi.fn();
    const { user } = await openPanel({ onRename });
    await user.click(screen.getByRole("button", { name: "Rename Newest chat" }));
    const input = screen.getByRole("textbox", { name: "Rename Newest chat" });
    await user.clear(input);
    await user.type(input, "Renamed chat{Enter}");
    expect(onRename).toHaveBeenCalledWith("today2", "Renamed chat");

    await user.click(screen.getByRole("button", { name: "Rename Newest chat" }));
    await user.type(screen.getByRole("textbox", { name: "Rename Newest chat" }), " extra{Escape}");
    expect(onRename).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("textbox", { name: /Rename/ })).toBeNull();
    // Escape inside the field cancels the edit only.
    expect(screen.getByRole("region", { name: "Saved conversations" })).toBeTruthy();
  });

  it("delete asks for confirmation; Cancel keeps it, Delete removes it", async () => {
    const onDelete = vi.fn();
    const { user } = await openPanel({ onDelete });
    await user.click(screen.getByRole("button", { name: "Delete Old question about CI" }));
    expect(screen.getByText("Delete this conversation?")).toBeTruthy();
    expect(onDelete).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Delete this conversation?")).toBeNull();
    expect(onDelete).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Delete Old question about CI" }));
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(onDelete).toHaveBeenCalledWith("old");
  });

  it("filters by title and reports no match", async () => {
    const { user } = await openPanel();
    const filter = screen.getByLabelText("Filter conversations");
    await user.type(filter, "parser");
    expect(screen.getByRole("button", { name: /^Who owns the parser/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Newest chat/ })).toBeNull();
    await user.clear(filter);
    await user.type(filter, "zzz");
    expect(screen.getByText("No conversations match that filter.")).toBeTruthy();
  });

  it("Escape closes the panel and focus returns to the trigger", async () => {
    const { user, trigger } = await openPanel();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Saved conversations" })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("arrow keys move between conversations", async () => {
    const { user } = await openPanel();
    const items = Array.from(document.querySelectorAll<HTMLElement>("[data-history-item]"));
    items[0].focus();
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(items[1]);
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(items[0]);
  });

  it("drawer mode is a modal dialog that traps Tab and closes on Escape", async () => {
    const { user, trigger } = await openPanel({ drawer: true });
    const dialog = screen.getByRole("dialog", { name: "Saved conversations" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.contains(document.activeElement)).toBe(true);

    const focusables = within(dialog).getAllByRole("button");
    focusables[focusables.length - 1].focus();
    for (let i = 0; i < 40; i++) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
});
