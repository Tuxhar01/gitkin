import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import CopyAnswerButton from "../components/CopyAnswerButton";
import { useScrollEdges } from "../hooks/useScrollEdges";

// Task 87 (Requirement 83.3): observers, listeners and timers added in Phase 14 are removed on unmount.

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function Scroller() {
  const ref = useScrollEdges();
  return <div ref={ref} data-testid="scroller" />;
}

describe("useScrollEdges cleanup", () => {
  it("removes the scroll listener, disconnects both observers and clears its attributes on unmount", () => {
    const disconnects = { resize: 0, mutation: 0 };
    class FakeResize {
      observe() {}
      disconnect() {
        disconnects.resize += 1;
      }
    }
    class FakeMutation {
      observe() {}
      disconnect() {
        disconnects.mutation += 1;
      }
    }
    vi.stubGlobal("ResizeObserver", FakeResize);
    vi.stubGlobal("MutationObserver", FakeMutation);
    const add = vi.spyOn(HTMLElement.prototype, "addEventListener");
    const remove = vi.spyOn(HTMLElement.prototype, "removeEventListener");

    const { unmount } = render(<Scroller />);
    const el = screen.getByTestId("scroller");
    expect(el.hasAttribute("data-fade-top")).toBe(true);
    const added = add.mock.calls.filter((c) => c[0] === "scroll" && typeof c[2] === "object" && (c[2] as AddEventListenerOptions).passive === true);
    expect(added.length).toBe(1);

    unmount();
    expect(remove.mock.calls.some((c) => c[0] === "scroll" && c[1] === added[0][1])).toBe(true);
    expect(disconnects).toEqual({ resize: 1, mutation: 1 });
    expect(el.hasAttribute("data-fade-top")).toBe(false);
  });
});

describe("CopyAnswerButton cleanup", () => {
  it("clears its confirmation timer on unmount", async () => {
    vi.useFakeTimers();
    Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn(async () => undefined) }, configurable: true });
    const clear = vi.spyOn(window, "clearTimeout");
    const { unmount } = render(<CopyAnswerButton getText={() => "text"} />);
    await act(async () => {
      screen.getByRole("button", { name: "Copy Kin's answer" }).click();
      await Promise.resolve();
    });
    expect(screen.getByTestId("copy-status").textContent).toBe("Copied");
    expect(vi.getTimerCount()).toBe(1);
    unmount();
    expect(clear).toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
});
