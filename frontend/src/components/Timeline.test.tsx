import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Timeline from "./Timeline";
import { SHA_A, SHA_B, makeTimeline } from "../test/fixtures";

describe("Timeline", () => {
  it("renders stage and basis badges, short SHAs and dates", () => {
    const { container } = render(<Timeline entries={makeTimeline()} />);
    expect(container.querySelector(".timeline__stage--introduced")?.textContent).toBe("introduced");
    expect(container.querySelector(".timeline__stage--fixed")?.textContent).toBe("fixed");
    expect(container.querySelector(".timeline__basis--documented")?.textContent).toBe("documented");
    expect(container.querySelector(".timeline__basis--inferred")?.textContent).toBe("inferred");
    expect(screen.getByText("aaaaaaa")).toBeTruthy();
    expect(screen.getByText("2021-05-06")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Open commit bbbbbbb (fixed, inferred)" })).toBeTruthy();
  });

  it("renders the order note and unknowns", () => {
    render(
      <Timeline
        entries={makeTimeline()}
        orderNote="Order is not causation."
        unknowns={["Why the timeout is 30s", "   "]}
      />,
    );
    expect(screen.getByText("Order is not causation.")).toBeTruthy();
    expect(screen.getByText("Unknowns")).toBeTruthy();
    expect(screen.getByText("Why the timeout is 30s")).toBeTruthy();
    expect(screen.getAllByRole("listitem")).toHaveLength(3); // 2 nodes + 1 non-blank unknown
  });

  it("calls onNodeClick with the clicked node's full SHA", async () => {
    const onNodeClick = vi.fn();
    const user = userEvent.setup();
    render(<Timeline entries={makeTimeline()} onNodeClick={onNodeClick} />);
    await user.click(screen.getByRole("button", { name: /Open commit bbbbbbb/ }));
    expect(onNodeClick).toHaveBeenCalledTimes(1);
    expect(onNodeClick).toHaveBeenCalledWith(SHA_B);
    await user.click(screen.getByRole("button", { name: /Open commit aaaaaaa/ }));
    expect(onNodeClick).toHaveBeenLastCalledWith(SHA_A);
  });

  it("has a focusable, labelled scroll container and titles on subjects", () => {
    const { container } = render(<Timeline entries={makeTimeline()} />);
    const list = screen.getByRole("list", { name: /Cited commits, scroll sideways/ });
    expect(list.getAttribute("tabindex")).toBe("0");
    const subject = container.querySelector(".timeline__subject");
    expect(subject?.getAttribute("title")).toBe(subject?.textContent);
  });

  it("keeps each node's accessible name and describes it with the subject and date", () => {
    render(<Timeline entries={makeTimeline()} />);
    const btn = screen.getByRole("button", { name: "Open commit aaaaaaa (introduced, documented)" });
    const ids = (btn.getAttribute("aria-describedby") ?? "").split(" ").filter(Boolean);
    expect(ids).toHaveLength(2);
    const described = ids.map((id) => document.getElementById(id)?.textContent);
    expect(described).toEqual(["Add lock", "2021-03-04"]);
  });

  it("omits aria-describedby when an entry has no subject or date", () => {
    render(<Timeline entries={[{ order: 1, sha: SHA_A, stage: "modified", basis: "inferred" }]} />);
    const btn = screen.getByRole("button", { name: "Open commit aaaaaaa (modified, inferred)" });
    expect(btn.hasAttribute("aria-describedby")).toBe(false);
  });

  it("renders nothing for an empty timeline", () => {
    const { container } = render(<Timeline entries={[]} orderNote="x" />);
    expect(container.firstChild).toBeNull();
  });
});
