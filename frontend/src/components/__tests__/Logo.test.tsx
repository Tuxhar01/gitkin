import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Logo, { type LogoVariant } from "../Logo";

const VARIANTS: LogoVariant[] = ["mark", "monogram", "wordmark", "full"];

// Moved from src/components/Logo.test.tsx (tasks 22/23); kept in full.
describe("Logo (original checks)", () => {
  it("exposes a single img named GitKin with no filters", () => {
    const { container } = render(<Logo variant="full" />);
    expect(screen.getAllByRole("img")).toHaveLength(1);
    expect(screen.getByRole("img", { name: "GitKin" })).toBeTruthy();
    expect(container.querySelector("filter")).toBeNull();
    expect(container.innerHTML).not.toMatch(/filter|shadow/i);
  });

  it("applies the gradient to the K only in the wordmark", () => {
    const { container } = render(<Logo variant="wordmark" />);
    const gradientId = container.querySelector("linearGradient")!.id;
    const filled = Array.from(container.querySelectorAll("path[fill]")).filter(
      (p) => p.getAttribute("fill") === `url(#${gradientId})`,
    );
    expect(filled).toHaveLength(1);
    const white = container.querySelectorAll('g[fill="#F5F5F7"] > path');
    expect(white).toHaveLength(5);
  });

  it("uses a unique gradient id per instance", () => {
    const { container } = render(
      <>
        <Logo variant="wordmark" />
        <Logo variant="mark" />
      </>,
    );
    const ids = Array.from(container.querySelectorAll("linearGradient")).map((g) => g.id);
    expect(ids).toHaveLength(2);
    expect(new Set(ids).size).toBe(2);
    expect(ids.every((id) => /^[\w-]+$/.test(id))).toBe(true);
  });
});

describe.each(VARIANTS)("Logo variant %s", (variant) => {
  it('has the accessible name "GitKin"', () => {
    render(<Logo variant={variant} />);
    expect(screen.getByRole("img", { name: "GitKin" })).toBeTruthy();
  });

  it("has no filter element, filter attribute or filter style", () => {
    const { container } = render(<Logo variant={variant} />);
    expect(container.querySelector("filter")).toBeNull();
    for (const el of Array.from(container.querySelectorAll("*"))) {
      expect(el.hasAttribute("filter")).toBe(false);
      expect(el.getAttribute("style") ?? "").not.toMatch(/filter/i);
      expect((el as SVGElement).style?.filter ?? "").toBe("");
    }
  });

  it("has no box-shadow, text-shadow or drop-shadow", () => {
    const { container } = render(<Logo variant={variant} />);
    expect(container.innerHTML).not.toMatch(/box-shadow|text-shadow|drop-shadow/i);
    for (const el of Array.from(container.querySelectorAll("[style]"))) {
      expect(el.getAttribute("style")).not.toMatch(/shadow/i);
    }
  });

  it("draws no divider line, stroke, or thin rect between parts", () => {
    const { container } = render(<Logo variant={variant} />);
    expect(container.querySelector("line, polyline, hr")).toBeNull();
    expect(container.querySelector("[stroke]")).toBeNull();
    // The only rect allowed is the 40x40 monogram tile in "full".
    const rects = Array.from(container.querySelectorAll("rect"));
    if (variant === "full") {
      expect(rects).toHaveLength(1);
      expect(rects[0].getAttribute("width")).toBe("40");
      expect(rects[0].getAttribute("height")).toBe("40");
    } else {
      expect(rects).toHaveLength(0);
    }
    // Glyph paths only: monogram 2, wordmark 6, full = tile monogram 2 + wordmark 6.
    const expected = { mark: 2, monogram: 2, wordmark: 6, full: 8 }[variant];
    expect(container.querySelectorAll("path")).toHaveLength(expected);
  });
});

describe("static brand SVGs in public/", () => {
  const FILES = ["favicon.svg", "gitkin-mark.svg", "gk-monogram.svg", "gitkin-wordmark.svg", "apple-touch-icon.svg"];
  const read = (f: string) => readFileSync(resolve(process.cwd(), "public", f), "utf8");

  it.each(FILES)("%s has no filter, drop-shadow or shadow", (file) => {
    const svg = read(file);
    expect(svg).not.toMatch(/<filter/i);
    expect(svg).not.toMatch(/drop-shadow/i);
    expect(svg).not.toMatch(/\sfilter\s*[=:]/i);
    expect(svg).not.toMatch(/<line[\s>]/i);
  });

  it("gitkin-wordmark.svg fills exactly one path with the gradient", () => {
    const svg = read("gitkin-wordmark.svg");
    const gradId = /<linearGradient[^>]*id="([^"]+)"/.exec(svg)![1];
    const filled = svg.match(new RegExp(`<path[^>]*fill="url\\(#${gradId}\\)"`, "g")) ?? [];
    expect(filled).toHaveLength(1);
  });
});
