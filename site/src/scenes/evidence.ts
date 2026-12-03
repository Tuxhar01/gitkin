import { evidenceLayout } from "../engine/formations.ts";
import { evidenceScreenPoints } from "../engine/viewLayout.ts";
import { pinVars, q, qa, type SceneCtx } from "./types.ts";

const NS = "http://www.w3.org/2000/svg";
const PER_LANE = 8;
/** The claim in the sample answer is anchored to lane 1, node 2. */
const TARGET = 1 * PER_LANE + 2;
const SAMPLE_SHA = "a41f9c2";

function el<K extends keyof SVGElementTagNameMap>(doc: Document, tag: K, cls: string): SVGElementTagNameMap[K] {
  const e = doc.createElementNS(NS, tag);
  e.setAttribute("class", cls);
  return e;
}

const smooth = (s: number): number => s * s * (3 - 2 * s);

const f1 = (n: number): string => n.toFixed(1);

/** Polyline through `pts` with corners rounded by quadratic curves of radius up to `r`. */
function roundedPath(pts: Array<[number, number]>, r: number): string {
  let d = `M${f1(pts[0][0])} ${f1(pts[0][1])}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const [px, py] = pts[i - 1];
    const [x, y] = pts[i];
    const [nx, ny] = pts[i + 1];
    const a = Math.min(r, Math.hypot(x - px, y - py) / 2);
    const b = Math.min(r, Math.hypot(nx - x, ny - y) / 2);
    const ax = x + ((px - x) / Math.hypot(x - px, y - py)) * a;
    const ay = y + ((py - y) / Math.hypot(x - px, y - py)) * a;
    const bx = x + ((nx - x) / Math.hypot(nx - x, ny - y)) * b;
    const by = y + ((ny - y) / Math.hypot(nx - x, ny - y)) * b;
    d += `L${f1(ax)} ${f1(ay)}Q${f1(x)} ${f1(y)} ${f1(bx)} ${f1(by)}`;
  }
  const last = pts[pts.length - 1];
  return d + `L${f1(last[0])} ${f1(last[1])}`;
}

/**
 * Connector from the card's right edge (at the quote's height) to the target node centre.
 * Normally a smooth cubic that leaves horizontally, so it stays right of the card. When the node
 * is not clearly to the right of the card, it exits right, goes up past the card, then across.
 */
export function connectorPath(sx: number, sy: number, cardTop: number, tx: number, ty: number): string {
  const gap = tx - sx;
  if (gap >= 80) {
    return `M${f1(sx)} ${f1(sy)}C${f1(sx + gap * 0.5)} ${f1(sy)} ${f1(tx - gap * 0.5)} ${f1(ty)} ${f1(tx)} ${f1(ty)}`;
  }
  const out = sx + 28;
  const lane = Math.max(8, Math.min(cardTop - 24, ty - 24, sy - 24));
  return roundedPath(
    [
      [sx, sy],
      [out, sy],
      [out, lane],
      [Math.max(tx, out), lane],
      [Math.max(tx, out), ty],
      [tx, ty],
    ],
    14,
  );
}

interface Overlay {
  svg: SVGSVGElement;
  lines: SVGPathElement[];
  nodes: SVGCircleElement[];
  link: SVGPathElement;
  ring: SVGCircleElement;
  dot: SVGCircleElement;
  label: SVGTextElement;
  place(): void;
  destroy(): void;
}

/** Builds the SVG overlay once; `place()` re-aligns it to the particle formation and the quote. */
function buildOverlay(c: SceneCtx, scene: Element, card: Element, quote: Element): Overlay | null {
  const svg = c.doc.getElementById("evidence-overlay") as unknown as SVGSVGElement | null;
  if (!svg) return null;
  const layout = evidenceLayout();
  const lanes = layout.laneY.map(() => el(c.doc, "path", "eo-lane"));
  // Merges are polylines that follow the same curve the particles take (linear x, smoothstep y).
  const merges = layout.merges.map(() => el(c.doc, "path", "eo-merge"));
  const nodes = layout.nodes.map(() => el(c.doc, "circle", "eo-node"));
  const link = el(c.doc, "path", "eo-link");
  const ring = el(c.doc, "circle", "eo-ring");
  const dot = el(c.doc, "circle", "eo-target");
  const label = el(c.doc, "text", "eo-label");
  label.textContent = SAMPLE_SHA;
  for (const p of [...lanes, ...merges, link]) p.setAttribute("pathLength", "100");
  svg.replaceChildren(...lanes, ...merges, ...nodes, link, ring, dot, label);
  const lines = [...lanes, ...merges];
  const index = (n: { lane: number; index: number }): number => n.lane * PER_LANE + n.index;

  const place = (): void => {
    const w = c.doc.documentElement.clientWidth;
    const h = c.win.innerHeight;
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    const pts = evidenceScreenPoints(w, h);
    lanes.forEach((p, l) => {
      const a = pts[l * PER_LANE];
      const b = pts[l * PER_LANE + PER_LANE - 1];
      p.setAttribute("d", `M${a.x.toFixed(1)} ${a.y.toFixed(1)}H${b.x.toFixed(1)}`);
    });
    layout.merges.forEach((m, k) => {
      const a = pts[index(m.from)];
      const b = pts[index(m.to)];
      let d = "";
      for (let i = 0; i <= 24; i++) {
        const s = i / 24;
        const x = a.x + (b.x - a.x) * s;
        const y = a.y + (b.y - a.y) * smooth(s);
        d += `${i === 0 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)}`;
      }
      merges[k].setAttribute("d", d);
    });
    nodes.forEach((n, i) => {
      n.setAttribute("cx", pts[i].x.toFixed(1));
      n.setAttribute("cy", pts[i].y.toFixed(1));
      n.setAttribute("r", "4.5");
    });
    const t = pts[TARGET];
    ring.setAttribute("cx", t.x.toFixed(1));
    ring.setAttribute("cy", t.y.toFixed(1));
    ring.setAttribute("r", "13");
    dot.setAttribute("cx", t.x.toFixed(1));
    dot.setAttribute("cy", t.y.toFixed(1));
    dot.setAttribute("r", "5.5");
    label.setAttribute("x", (t.x + 18).toFixed(1));
    label.setAttribute("y", (t.y - 16).toFixed(1));
    // Where the quote sits when the scene is pinned: its offset inside the scene plus the nav height.
    const qr = quote.getBoundingClientRect();
    const sr = scene.getBoundingClientRect();
    const cr = card.getBoundingClientRect();
    const top = sr.top - c.navHeight;
    // Leave the card's right border at the highlight's height, so the path never enters the text.
    const sy = qr.top - top + qr.height / 2;
    link.setAttribute("d", connectorPath(cr.right, sy, cr.top - top, t.x, t.y));
  };
  return { svg, lines, nodes, link, ring, dot, label, place, destroy: () => svg.replaceChildren() };
}

/**
 * Chapter 04: lanes draw with scroll, nodes pop in, then the evidence chain plays through
 * one sample claim: highlight the quote, draw a line to its commit node, tick it verified,
 * badge it documented, and strike through the claim that failed verification.
 */
export function evidenceScene(c: SceneCtx, cleanups: Array<() => void>): void {
  const sec = c.doc.getElementById("evidence");
  const scene = sec && q(sec, ".scene");
  const card = sec && q(sec, ".answer-card");
  const quote = card && q(card, ".ac-quote");
  if (!sec || !scene || !card || !quote) return;
  const { gsap } = c;

  const label = q(card, ".ac-label");
  const question = q(card, ".ac-q");
  const claim = q(card, ".ac-claim");
  const hl = q(card, ".ac-hl");
  const [pQuote, pSha, pOk, pBadge] = qa(card, ".ac-chain li");
  const tick = q(card, ".tick path");
  const drop = q(card, ".ac-drop");
  const dropText = q(card, ".ac-drop-text");
  const strike = q(card, ".strike");
  const tag = q(card, ".ac-drop-tag");
  if (!label || !question || !claim || !hl || !pQuote || !pSha || !pOk || !pBadge || !tick || !drop || !dropText || !strike || !tag) return;

  const overlay = c.plan.overlay ? buildOverlay(c, scene, card, quote) : null;
  if (overlay) {
    overlay.place();
    cleanups.push(overlay.destroy);
    const onResize = (): void => overlay.place();
    c.win.addEventListener("resize", onResize);
    cleanups.push(() => c.win.removeEventListener("resize", onResize));
  }

  // Hidden starting states (set here, so the static page is complete without JS).
  gsap.set([label, question, drop], { opacity: 0, y: 14 });
  gsap.set(claim, { opacity: 0 });
  gsap.set([pQuote, pSha, pOk], { opacity: 0.28 });
  gsap.set(pBadge, { opacity: 0, scale: 0.88 });
  gsap.set(hl, { scaleX: 0 });
  gsap.set(tick, { strokeDashoffset: 100 });
  gsap.set(strike, { scaleX: 0 });
  gsap.set(tag, { opacity: 0 });

  const scrollTrigger = c.plan.pin
    ? { ...pinVars(c, scene, 2), scrub: 0.6, onRefresh: () => overlay?.place() }
    : { trigger: card, start: "top 82%", end: "bottom 42%", scrub: 0.6 };
  const tl = gsap.timeline({ defaults: { ease: "none" }, scrollTrigger });

  if (overlay) {
    gsap.set(overlay.lines, { strokeDashoffset: 100 });
    gsap.set(overlay.link, { strokeDashoffset: 100 });
    gsap.set(overlay.nodes, { opacity: 0, scale: 0, transformOrigin: "50% 50%" });
    gsap.set([overlay.ring, overlay.dot], { opacity: 0, scale: 0, transformOrigin: "50% 50%" });
    gsap.set(overlay.label, { opacity: 0 });
    gsap.set(overlay.svg, { opacity: 0 });
    tl.to(overlay.svg, { opacity: 1, duration: 0.7 }, 0);
    tl.to(overlay.lines, { strokeDashoffset: 0, duration: 1.3, stagger: 0.12 }, 0.1);
    tl.to(overlay.nodes, { opacity: 1, scale: 1, duration: 0.5, stagger: 0.045 }, 0.5);
  }

  tl.to([label, question], { opacity: 1, y: 0, duration: 0.7, stagger: 0.2 }, 2.0);
  tl.to(claim, { opacity: 1, duration: 0.7 }, 2.9);
  tl.to(hl, { scaleX: 1, duration: 0.9 }, 3.7);
  tl.to(pQuote, { opacity: 1, duration: 0.5 }, 4.3);
  if (overlay) {
    tl.to(overlay.link, { strokeDashoffset: 0, duration: 1.4 }, 4.6);
    tl.to([overlay.ring, overlay.dot], { opacity: 1, scale: 1, duration: 0.5 }, 5.8);
    tl.to(overlay.label, { opacity: 1, duration: 0.5 }, 6.0);
  }
  tl.to(pSha, { opacity: 1, duration: 0.5 }, 5.8);
  tl.to(pOk, { opacity: 1, duration: 0.5 }, 6.4);
  tl.to(tick, { strokeDashoffset: 0, duration: 0.6 }, 6.4);
  tl.to(pBadge, { opacity: 1, scale: 1, duration: 0.5 }, 7.1);
  tl.to(drop, { opacity: 1, y: 0, duration: 0.7 }, 7.7);
  tl.to(strike, { scaleX: 1, duration: 0.7 }, 8.5);
  tl.to(dropText, { opacity: 0.7, duration: 0.5 }, 8.6);
  tl.to(tag, { opacity: 1, duration: 0.5 }, 9.0);
  if (overlay) tl.to(overlay.svg, { opacity: 0, duration: 0.6 }, 9.4);
  else tl.to({}, { duration: 0.4 }, 9.4);

  if (c.plan.pin && tl.scrollTrigger) c.pins.set("evidence", tl.scrollTrigger);
}
