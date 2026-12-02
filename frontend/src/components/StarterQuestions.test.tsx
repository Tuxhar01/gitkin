import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import StarterQuestions, { STARTER_CARDS } from "./StarterQuestions";

describe("StarterQuestions", () => {
  it("renders four categorized cards whose names include the prompt", () => {
    render(<StarterQuestions onAsk={() => {}} />);
    const group = screen.getByRole("group", { name: "Starter questions" });
    expect(group).toBeTruthy();
    expect(STARTER_CARDS.map((c) => c.category)).toEqual([
      "Technology Stack",
      "Project Evolution",
      "Architecture",
      "Key Commits",
    ]);
    for (const { category, prompt } of STARTER_CARDS) {
      const button = screen.getByRole("button", { name: new RegExp(prompt.replace(/[?.,]/g, "\\$&")) });
      expect(button.textContent).toContain(category);
    }
  });

  it("calls onAsk with the prompt only after a click", async () => {
    const onAsk = vi.fn();
    const user = userEvent.setup();
    render(<StarterQuestions onAsk={onAsk} />);
    expect(onAsk).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Which commits introduced/ }));
    expect(onAsk).toHaveBeenCalledWith("Which commits introduced the most significant changes?");
  });

  it("disables every card while busy", async () => {
    const onAsk = vi.fn();
    const user = userEvent.setup();
    render(<StarterQuestions disabled onAsk={onAsk} />);
    const buttons = screen.getAllByRole("button") as HTMLButtonElement[];
    expect(buttons).toHaveLength(4);
    expect(buttons.every((b) => b.disabled)).toBe(true);
    await user.click(buttons[0]);
    expect(onAsk).not.toHaveBeenCalled();
  });
});
