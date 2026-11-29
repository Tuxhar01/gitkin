import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import TypedInput from "./TypedInput";

describe("TypedInput", () => {
  it("submits the trimmed question and clears the field", async () => {
    const onSubmit = vi.fn();
    const user = userEvent.setup();
    render(<TypedInput onSubmit={onSubmit} />);
    const field = screen.getByLabelText("Or type your question") as HTMLInputElement;
    await user.type(field, "  why the lock?  {Enter}");
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith("why the lock?");
    expect(field.value).toBe("");
  });

  it("does not submit a blank question", async () => {
    const onSubmit = vi.fn();
    const user = userEvent.setup();
    render(<TypedInput onSubmit={onSubmit} />);
    const ask = screen.getByRole("button", { name: "Ask the ghost this question" }) as HTMLButtonElement;
    expect(ask.disabled).toBe(true);
    await user.type(screen.getByLabelText("Or type your question"), "   {Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("is disabled when told to be", () => {
    render(<TypedInput onSubmit={vi.fn()} disabled />);
    expect((screen.getByLabelText("Or type your question") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Ask the ghost this question" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
