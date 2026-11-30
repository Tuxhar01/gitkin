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

  it("wordmark: G, i, t in #F5F5F7 and K, i, n in lavender #A18AE2, no gradient", () => {
    const { container } = render(<Logo variant="wordmark" />);
    const git = container.querySelectorAll('g[data-part="git"][fill="#F5F5F7"] > path');
    const kin = container.querySelectorAll('g[data-part="kin"][fill="#A18AE2"] > path');
    expect(git).toHaveLength(3);
    expect(kin).toHaveLength(3);
    // G path is first in "Git"; K path (translate 80) is first in "Kin".
    expect(git[0].getAttribute("d")).toBe(
      "M36.38 8.53A20 20 0 1 0 40 20H22V27H30.95A13 13 0 1 1 30.65 12.54Z",
    );
    expect(kin[0].getAttribute("transform")).toBe("translate(80 0)");
    expect(kin[0].getAttribute("d")).toMatch(/^M0 0H7V40H0Z M6 22L28 0H37\.9L6 31\.9Z/);
    expect(container.querySelector("linearGradient")).toBeNull();
  });

  it("monogram: G is #A18AE2 and K uses a vertical #EEEAF7 to #9478D9 gradient", () => {
    const { container } = render(<Logo variant="mark" />);
    const paths = container.querySelectorAll("path");
    expect(paths[0].getAttribute("fill")).toBe("#A18AE2");
    const grad = container.querySelector("linearGradient")!;
    expect(paths[1].getAttribute("fill")).toBe(`url(#${grad.id})`);
    expect(grad.getAttribute("x1")).toBe(grad.getAttribute("x2"));
    const stops = Array.from(grad.querySelectorAll("stop"));
    expect(stops.map((s) => s.getAttribute("stop-color"))).toEqual(["#EEEAF7", "#9478D9"]);
  });

  it("uses a unique gradient id per instance", () => {
    const { container } = render(
      <>
        <Logo variant="full" />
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

  const MONOGRAM_FILES = ["favicon.svg", "apple-touch-icon.svg", "gitkin-mark.svg", "gk-monogram.svg"];

  it.each(MONOGRAM_FILES)("%s: lavender G, gradient K from #EEEAF7 to #9478D9", (file) => {
    const svg = read(file);
    expect(svg).toMatch(/<path fill="#A18AE2" d="M36\.38/);
    const gradId = /<linearGradient[^>]*id="([^"]+)"/.exec(svg)![1];
    expect(svg).toMatch(/x1="0" y1="0" x2="0" y2="40"/);
    expect(svg).toMatch(/offset="0" stop-color="#EEEAF7"/);
    expect(svg).toMatch(/offset="1" stop-color="#9478D9"/);
    const filled = svg.match(new RegExp(`<path[^>]*fill="url\\(#${gradId}\\)"`, "g")) ?? [];
    expect(filled).toHaveLength(1);
    expect(svg).not.toMatch(/#F5F5F7/i);
  });

  it.each(["favicon.svg", "apple-touch-icon.svg"])("%s keeps the obsidian #0D0B14 background", (file) => {
    expect(read(file)).toMatch(/<rect[^>]*fill="#0D0B14"/);
  });

  it("gitkin-wordmark.svg: Git in #F5F5F7, Kin in #A18AE2, no gradient", () => {
    const svg = read("gitkin-wordmark.svg");
    const git = /<g fill="#F5F5F7">([\s\S]*?)<\/g>/.exec(svg)![1];
    const kin = /<g fill="#A18AE2">([\s\S]*?)<\/g>/.exec(svg)![1];
    expect(git.match(/<path/g)).toHaveLength(3);
    expect(kin.match(/<path/g)).toHaveLength(3);
    expect(kin).toContain('d="M0 0H7V40H0Z M6 22L28 0H37.9L6 31.9Z');
    expect(svg).not.toMatch(/linearGradient/i);
  });

  it.each(FILES)("%s has no glow, blur, stroke or divider", (file) => {
    const svg = read(file);
    expect(svg).not.toMatch(/glow|blur|feGaussian|stroke|<hr|<polyline/i);
  });
});
