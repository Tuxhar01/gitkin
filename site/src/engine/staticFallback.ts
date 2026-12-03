// Static composition: an SVG generated from the constellation formation data. It covers
// reduced motion, no JS (a copy is inlined in index.html by tools/gen-static-svg.mjs)
// and the case where both renderers fail.
import { ROLE_EDGE, ROLE_NODE, generateFormation } from "./formations.ts";

export const STATIC_VIEWBOX = { w: 1200, h: 800 } as const;

const f1 = (n: number): string => (Math.round(n * 10) / 10).toString();

export function buildStaticSvgInner(count = 520, seed = 20260): string {
  const f = generateFormation("constellation", count, seed);
  const dust: string[] = [];
  const edge: string[] = [];
  const node: string[] = [];
  for (let i = 0; i < count; i++) {
    const z = f.positions[i * 3 + 2];
    const k = 1 + z * 0.14;
    const x = 770 + f.positions[i * 3] * 470 * k;
    const y = 410 - f.positions[i * 3 + 1] * 340 * k;
    const role = f.roles[i];
    if (role === ROLE_NODE) node.push(`<circle cx="${f1(x)}" cy="${f1(y)}" r="${f1(2.2 * k)}"/>`);
    else if (role === ROLE_EDGE) edge.push(`<circle cx="${f1(x)}" cy="${f1(y)}" r="${f1(1.3 * k)}"/>`);
    else dust.push(`<circle cx="${f1(x)}" cy="${f1(y)}" r="${f1(1 * k)}"/>`);
  }
  return (
    `<g fill="#A18AE2" fill-opacity="0.28">${dust.join("")}</g>` +
    `<g fill="#A18AE2" fill-opacity="0.6">${edge.join("")}</g>` +
    `<g fill="#F5F5F7" fill-opacity="0.9">${node.join("")}</g>`
  );
}

/** A standalone SVG element for the controller to insert. */
export function createStaticElement(doc: Document = document): SVGSVGElement {
  const svg = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "stage-fallback");
  svg.setAttribute("viewBox", `0 0 ${STATIC_VIEWBOX.w} ${STATIC_VIEWBOX.h}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid slice");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = buildStaticSvgInner();
  return svg;
}
