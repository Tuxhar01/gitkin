// Pure, deterministic particle formations. Every generator takes (count, seed)
// and returns 3 * count finite floats inside [-1, 1]^3. Particle order is the
// same in every formation: nodes first, then structure, then dust. That keeps
// node particles travelling to node positions when formations morph.

export type FormationName = "constellation" | "scatter" | "waveform" | "evidence" | "frame";

export const FORMATION_ORDER: readonly FormationName[] = ["constellation", "scatter", "waveform", "evidence", "frame"];

/** Chapter markup uses `branches`; the engine calls the same formation `evidence`. */
export function resolveFormationName(name: string): FormationName | null {
  if (name === "branches") return "evidence";
  if (name === "constellation-dim") return "constellation";
  return (FORMATION_ORDER as readonly string[]).includes(name) ? (name as FormationName) : null;
}

export const ROLE_DUST = 0;
export const ROLE_EDGE = 1;
export const ROLE_NODE = 2;

export interface Formation {
  name: FormationName;
  /** 3 * count floats in [-1, 1]. */
  positions: Float32Array;
  /** Per particle: 0 dust, 1 structure, 2 node. */
  roles: Uint8Array;
  /** Node anchor positions (3 floats each), for alignment with the SVG drawings. */
  nodes: Float32Array;
}

/** mulberry32: small, fast, deterministic. */
export function makeRng(seed: number): () => number {
  let a = (Math.trunc(Number.isFinite(seed) ? seed : 0) ^ 0x9e3779b9) >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function gauss(rng: () => number): number {
  // Box-Muller; 1 - u keeps log() finite.
  const u = 1 - rng();
  const v = rng();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}

const clamp1 = (v: number): number => (v > 1 ? 1 : v < -1 ? -1 : Number.isFinite(v) ? v : 0);
const lerp = (a: number, b: number, t: number): number => a + (b - a) * t;
const smooth = (t: number): number => t * t * (3 - 2 * t);

type V3 = readonly [number, number, number];

/** Number of particles in each layer: [nodes, structure], the rest is dust. */
function split(count: number, nodeShare: number, structShare: number): [number, number] {
  const nodes = Math.min(count, Math.floor(count * nodeShare));
  const struct = Math.min(count - nodes, Math.floor(count * structShare));
  return [nodes, struct];
}

class Builder {
  readonly positions: Float32Array;
  readonly roles: Uint8Array;
  readonly count: number;
  constructor(count: number) {
    this.count = count;
    this.positions = new Float32Array(count * 3);
    this.roles = new Uint8Array(count);
  }
  set(i: number, x: number, y: number, z: number, role: number): void {
    this.positions[i * 3] = clamp1(x);
    this.positions[i * 3 + 1] = clamp1(y);
    this.positions[i * 3 + 2] = clamp1(z);
    this.roles[i] = role;
  }
}

// ---------------------------------------------------------------- constellation

const trunk = (u: number): V3 => [
  -0.92 + 1.84 * u,
  0.3 * Math.sin(u * 2.7 + 0.5) - 0.08 + 0.1 * Math.sin(u * 7.3),
  0.38 * Math.sin(u * 3.3 + 1.1),
];

interface Branch {
  from: V3;
  to: V3;
  bulge: V3;
  merges: boolean;
  /** Commit positions along the branch, 0..1. */
  commits: number[];
}

function constellationBranches(): Branch[] {
  const t = trunk;
  return [
    { from: t(0.1), to: t(0.46), bulge: [0, 0.46, 0.28], merges: true, commits: [0.35, 0.68] },
    { from: t(0.28), to: t(0.74), bulge: [0, -0.52, -0.3], merges: true, commits: [0.25, 0.5, 0.78] },
    { from: t(0.55), to: t(0.94), bulge: [0.04, 0.5, -0.22], merges: true, commits: [0.4, 0.72] },
    { from: t(0.2), to: [t(0.2)[0] + 0.5, 0.82, 0.5], bulge: [0.12, -0.1, 0.18], merges: false, commits: [0.5, 1] },
    { from: t(0.62), to: [t(0.62)[0] + 0.12, -0.84, 0.36], bulge: [0.2, 0, -0.16], merges: false, commits: [0.55, 1] },
  ];
}

function branchPoint(b: Branch, s: number): V3 {
  const arc = Math.pow(Math.sin(Math.PI * Math.min(1, s)), 0.85);
  return [
    lerp(b.from[0], b.to[0], s) + b.bulge[0] * arc,
    lerp(b.from[1], b.to[1], s) + b.bulge[1] * arc,
    lerp(b.from[2], b.to[2], s) + b.bulge[2] * arc,
  ];
}

interface Anchor {
  p: V3;
  weight: number;
}

function constellationAnchors(): Anchor[] {
  const anchors: Anchor[] = [];
  for (let k = 0; k < 13; k++) anchors.push({ p: trunk(0.03 + (k / 12) * 0.94), weight: 1 });
  for (const b of constellationBranches()) {
    for (const s of b.commits) anchors.push({ p: branchPoint(b, s), weight: 1 });
    if (b.merges) anchors.push({ p: b.to, weight: 3.4 }); // merge node: dense cluster
    anchors.push({ p: b.from, weight: 1.6 }); // fork node
  }
  return anchors;
}

export function constellationFormation(count: number, seed: number): Formation {
  const rng = makeRng(seed ^ 0x1001);
  const out = new Builder(count);
  const anchors = constellationAnchors();
  const totalW = anchors.reduce((s, a) => s + a.weight, 0);
  const branches = constellationBranches();
  const [nNodes, nStruct] = split(count, 0.12, 0.5);

  let i = 0;
  let acc = 0;
  let ai = 0;
  for (; i < nNodes; i++) {
    // Walk anchors proportionally to weight so merge nodes get more particles.
    while (ai < anchors.length - 1 && acc + anchors[ai].weight < ((i + 0.5) / nNodes) * totalW) acc += anchors[ai++].weight;
    const a = anchors[ai];
    const sigma = 0.012 + 0.012 * Math.sqrt(a.weight);
    out.set(i, a.p[0] + gauss(rng) * sigma, a.p[1] + gauss(rng) * sigma, a.p[2] + gauss(rng) * sigma, ROLE_NODE);
  }
  for (const end = nNodes + nStruct; i < end; i++) {
    const r = rng();
    let p: V3;
    if (r < 0.42) p = trunk(rng());
    else {
      const b = branches[Math.min(branches.length - 1, Math.floor(((r - 0.42) / 0.58) * branches.length))];
      p = branchPoint(b, rng());
    }
    const j = 0.01;
    out.set(i, p[0] + gauss(rng) * j, p[1] + gauss(rng) * j, p[2] + gauss(rng) * j, ROLE_EDGE);
  }
  for (; i < count; i++) {
    out.set(i, gauss(rng) * 0.5, gauss(rng) * 0.36, gauss(rng) * 0.4, ROLE_DUST);
  }
  return finish("constellation", out, anchors.map((a) => a.p));
}

// -------------------------------------------------------------------- scatter

export function scatterFormation(count: number, seed: number): Formation {
  const rng = makeRng(seed ^ 0x2002);
  const out = new Builder(count);
  const [nNodes, nStruct] = split(count, 0.03, 0.3);
  const nodes: V3[] = [];
  let i = 0;
  // Isolated surviving commits, far apart.
  for (; i < nNodes; i++) {
    const p: V3 = [(rng() * 2 - 1) * 0.9, (rng() * 2 - 1) * 0.75, (rng() * 2 - 1) * 0.7];
    nodes.push(p);
    out.set(i, p[0], p[1], p[2], ROLE_NODE);
  }
  // Torn fragments: short drifting streaks of two to five particles.
  let cx = 0, cy = 0, cz = 0, dx = 0, dy = 0, left = 0;
  for (const end = nNodes + nStruct; i < end; i++) {
    if (left <= 0) {
      cx = (rng() * 2 - 1) * 0.95;
      cy = (rng() * 2 - 1) * 0.8;
      cz = (rng() * 2 - 1) * 0.75;
      const ang = rng() * Math.PI * 2;
      dx = Math.cos(ang) * 0.025;
      dy = Math.sin(ang) * 0.025;
      left = 2 + Math.floor(rng() * 4);
    }
    left--;
    out.set(i, cx, cy, cz, ROLE_EDGE);
    cx += dx + gauss(rng) * 0.006;
    cy += dy + gauss(rng) * 0.006;
  }
  for (; i < count; i++) {
    out.set(i, (rng() * 2 - 1) * 1.0, (rng() * 2 - 1) * 0.9, (rng() * 2 - 1) * 0.8, ROLE_DUST);
  }
  return finish("scatter", out, nodes);
}

// ------------------------------------------------------------------- waveform

const RIBBONS = [
  { amp: 0.34, k: 7.0, ph: 0.0, y: 0.0, z: 0.0, w: 1.4 },
  { amp: 0.26, k: 9.5, ph: 1.3, y: 0.02, z: 0.14, w: 1.1 },
  { amp: 0.2, k: 12.5, ph: 2.6, y: -0.02, z: -0.16, w: 1.0 },
  { amp: 0.16, k: 16.0, ph: 0.7, y: 0.05, z: 0.3, w: 0.8 },
  { amp: 0.12, k: 5.0, ph: 4.0, y: -0.06, z: -0.32, w: 0.9 },
  { amp: 0.09, k: 21.0, ph: 3.2, y: 0.0, z: 0.0, w: 0.6 },
];

function voiceEnvelope(x: number): number {
  // A spoken phrase: swells in the middle, with two softer side lobes.
  return 0.18 + 0.82 * Math.exp(-((x - 0.02) * (x - 0.02)) / 0.22) * (0.75 + 0.25 * Math.cos(x * 9));
}

export function waveformFormation(count: number, seed: number): Formation {
  const rng = makeRng(seed ^ 0x3003);
  const out = new Builder(count);
  const [nNodes, nStruct] = split(count, 0.06, 0.74);
  const wsum = RIBBONS.reduce((s, r) => s + r.w, 0);
  const nodes: V3[] = [];
  const ribbonPoint = (r: (typeof RIBBONS)[number], x: number): V3 => [
    x,
    r.y + r.amp * voiceEnvelope(x) * Math.sin(r.k * x + r.ph),
    r.z * (0.6 + 0.4 * voiceEnvelope(x)),
  ];
  let i = 0;
  for (; i < nNodes; i++) {
    // Crest nodes: peaks of the principal ribbons.
    const r = RIBBONS[i % 3];
    const x = (rng() * 2 - 1) * 0.9;
    const kPeak = Math.round((r.k * x + r.ph - Math.PI / 2) / Math.PI);
    const xp = Math.max(-0.95, Math.min(0.95, (kPeak * Math.PI + Math.PI / 2 - r.ph) / r.k));
    const p = ribbonPoint(r, xp);
    if (i < 12) nodes.push(p);
    out.set(i, p[0] + gauss(rng) * 0.01, p[1] + gauss(rng) * 0.01, p[2] + gauss(rng) * 0.01, ROLE_NODE);
  }
  for (const end = nNodes + nStruct; i < end; i++) {
    let pick = rng() * wsum;
    let r = RIBBONS[0];
    for (const cand of RIBBONS) {
      r = cand;
      pick -= cand.w;
      if (pick <= 0) break;
    }
    const x = (rng() * 2 - 1) * 0.98;
    const p = ribbonPoint(r, x);
    out.set(i, p[0], p[1] + gauss(rng) * 0.008, p[2] + gauss(rng) * 0.012, ROLE_EDGE);
  }
  for (; i < count; i++) {
    const x = (rng() * 2 - 1) * 1.0;
    out.set(i, x, gauss(rng) * 0.2 * (0.4 + voiceEnvelope(x)), gauss(rng) * 0.3, ROLE_DUST);
  }
  return finish("waveform", out, nodes);
}

// ------------------------------------------------------------------- evidence

export interface EvidenceNode {
  lane: number;
  index: number;
  x: number;
  y: number;
  z: number;
}
export interface EvidenceMerge {
  from: EvidenceNode;
  to: EvidenceNode;
}
export interface EvidenceLayout {
  laneY: number[];
  nodes: EvidenceNode[];
  merges: EvidenceMerge[];
}

const LANES = 4;
const PER_LANE = 8;

/** Fixed layout, independent of seed, in the same [-1, 1] space as the particles. */
export function evidenceLayout(): EvidenceLayout {
  const laneY = [0.6, 0.2, -0.2, -0.6];
  const nodes: EvidenceNode[] = [];
  for (let l = 0; l < LANES; l++) {
    for (let k = 0; k < PER_LANE; k++) {
      nodes.push({ lane: l, index: k, x: -0.88 + (1.76 * k) / (PER_LANE - 1), y: laneY[l], z: 0 });
    }
  }
  const at = (lane: number, index: number): EvidenceNode => nodes[lane * PER_LANE + index];
  const merges: EvidenceMerge[] = [
    { from: at(0, 1), to: at(1, 2) },
    { from: at(1, 3), to: at(2, 4) },
    { from: at(2, 5), to: at(3, 6) },
    { from: at(3, 2), to: at(2, 3) },
    { from: at(1, 5), to: at(0, 6) },
  ];
  return { laneY, nodes, merges };
}

/** Node positions mapped into an SVG viewBox of `w` x `h` with `pad` inset (y flipped). */
export function evidenceSvgPoints(w: number, h: number, pad = 0): { x: number; y: number; lane: number; index: number }[] {
  return evidenceLayout().nodes.map((n) => ({
    lane: n.lane,
    index: n.index,
    x: pad + ((n.x + 1) / 2) * (w - 2 * pad),
    y: pad + ((1 - n.y) / 2) * (h - 2 * pad),
  }));
}

export function evidenceFormation(count: number, seed: number): Formation {
  const rng = makeRng(seed ^ 0x4004);
  const out = new Builder(count);
  const layout = evidenceLayout();
  const [nNodes, nStruct] = split(count, 0.1, 0.78);
  let i = 0;
  for (; i < nNodes; i++) {
    const n = layout.nodes[Math.floor(((i + 0.5) / nNodes) * layout.nodes.length)];
    out.set(i, n.x + gauss(rng) * 0.012, n.y + gauss(rng) * 0.012, n.z + gauss(rng) * 0.012, ROLE_NODE);
  }
  const laneLen = 1.76 * LANES;
  const mergeLen = layout.merges.length * 0.55;
  for (const end = nNodes + nStruct; i < end; i++) {
    if (rng() * (laneLen + mergeLen) < laneLen) {
      const l = Math.floor(rng() * LANES);
      out.set(i, -0.88 + rng() * 1.76, layout.laneY[l] + gauss(rng) * 0.006, gauss(rng) * 0.01, ROLE_EDGE);
    } else {
      const m = layout.merges[Math.floor(rng() * layout.merges.length)];
      const s = rng();
      const e = smooth(s);
      out.set(i, lerp(m.from.x, m.to.x, s), lerp(m.from.y, m.to.y, e) + gauss(rng) * 0.006, gauss(rng) * 0.01, ROLE_EDGE);
    }
  }
  for (; i < count; i++) {
    out.set(i, (rng() * 2 - 1) * 1.0, (rng() * 2 - 1) * 0.85, gauss(rng) * 0.25, ROLE_DUST);
  }
  return finish("evidence", out, layout.nodes.map((n) => [n.x, n.y, n.z] as V3));
}

// ---------------------------------------------------------------------- frame

/** Half extents in formation units. HW stays at most 1: positions are clamped to the formation cube. Sized so the Chapter 05 screenshot fills about 55% of a wide viewport. */
export const FRAME_HW = 1.0;
export const FRAME_HH = 0.66;
const FRAME_R = 0.1;

/** Point on the rounded-rectangle outline for s in [0, 1). */
export function framePoint(s: number): [number, number] {
  const straightW = 2 * (FRAME_HW - FRAME_R);
  const straightH = 2 * (FRAME_HH - FRAME_R);
  const arc = (Math.PI / 2) * FRAME_R;
  const total = 2 * straightW + 2 * straightH + 4 * arc;
  let d = (((s % 1) + 1) % 1) * total;
  const cornerX = FRAME_HW - FRAME_R;
  const cornerY = FRAME_HH - FRAME_R;
  const seg = [straightW, arc, straightH, arc, straightW, arc, straightH, arc];
  let k = 0;
  while (k < seg.length - 1 && d > seg[k]) d -= seg[k++];
  const f = seg[k] > 0 ? d / seg[k] : 0;
  switch (k) {
    case 0: return [lerp(-cornerX, cornerX, f), FRAME_HH];
    case 1: return [cornerX + FRAME_R * Math.sin(f * Math.PI / 2), cornerY + FRAME_R * Math.cos(f * Math.PI / 2)];
    case 2: return [FRAME_HW, lerp(cornerY, -cornerY, f)];
    case 3: return [cornerX + FRAME_R * Math.cos(f * Math.PI / 2), -cornerY - FRAME_R * Math.sin(f * Math.PI / 2)];
    case 4: return [lerp(cornerX, -cornerX, f), -FRAME_HH];
    case 5: return [-cornerX - FRAME_R * Math.sin(f * Math.PI / 2), -cornerY - FRAME_R * Math.cos(f * Math.PI / 2)];
    case 6: return [-FRAME_HW, lerp(-cornerY, cornerY, f)];
    default: return [-cornerX - FRAME_R * Math.cos(f * Math.PI / 2), cornerY + FRAME_R * Math.sin(f * Math.PI / 2)];
  }
}

export function frameFormation(count: number, seed: number): Formation {
  const rng = makeRng(seed ^ 0x5005);
  const out = new Builder(count);
  const [nNodes, nStruct] = split(count, 0.04, 0.8);
  const nodes: V3[] = [];
  let i = 0;
  for (; i < nNodes; i++) {
    // Bright anchors at the four corners and the midpoints of each side.
    const s = ((i % 8) / 8 + 0.0625) % 1;
    const [x, y] = framePoint(s);
    if (i < 8) nodes.push([x, y, 0]);
    out.set(i, x + gauss(rng) * 0.01, y + gauss(rng) * 0.01, gauss(rng) * 0.01, ROLE_NODE);
  }
  for (const end = nNodes + nStruct; i < end; i++) {
    const [x, y] = framePoint(rng());
    out.set(i, x + gauss(rng) * 0.004, y + gauss(rng) * 0.004, gauss(rng) * 0.006, ROLE_EDGE);
  }
  for (; i < count; i++) {
    // Dust stays outside the plane so the screenshot is not covered.
    let x = 0, y = 0;
    for (let tries = 0; tries < 6; tries++) {
      x = gauss(rng) * 0.7;
      y = gauss(rng) * 0.55;
      if (Math.abs(x) > FRAME_HW + 0.04 || Math.abs(y) > FRAME_HH + 0.04) break;
      x *= 1.7;
      y *= 1.7;
    }
    out.set(i, x, y, gauss(rng) * 0.35, ROLE_DUST);
  }
  return finish("frame", out, nodes);
}

// ------------------------------------------------------------------- dispatch

function finish(name: FormationName, b: Builder, nodePts: readonly V3[]): Formation {
  const nodes = new Float32Array(nodePts.length * 3);
  nodePts.forEach((p, k) => {
    nodes[k * 3] = clamp1(p[0]);
    nodes[k * 3 + 1] = clamp1(p[1]);
    nodes[k * 3 + 2] = clamp1(p[2]);
  });
  return { name, positions: b.positions, roles: b.roles, nodes };
}

const GENERATORS: Record<FormationName, (count: number, seed: number) => Formation> = {
  constellation: constellationFormation,
  scatter: scatterFormation,
  waveform: waveformFormation,
  evidence: evidenceFormation,
  frame: frameFormation,
};

function sanitiseCount(count: number): number {
  return Number.isFinite(count) ? Math.max(0, Math.min(20000, Math.floor(count))) : 0;
}

export function generateFormation(name: FormationName, count: number, seed: number): Formation {
  return GENERATORS[name](sanitiseCount(count), seed);
}

/** Position-only convenience wrappers: `(count, seed) => Float32Array`. */
export const constellation = (count: number, seed: number): Float32Array => constellationFormation(sanitiseCount(count), seed).positions;
export const scatter = (count: number, seed: number): Float32Array => scatterFormation(sanitiseCount(count), seed).positions;
export const waveform = (count: number, seed: number): Float32Array => waveformFormation(sanitiseCount(count), seed).positions;
export const evidence = (count: number, seed: number): Float32Array => evidenceFormation(sanitiseCount(count), seed).positions;
export const frame = (count: number, seed: number): Float32Array => frameFormation(sanitiseCount(count), seed).positions;

export interface ParticleAttributes {
  /** Relative point size, about 0.55 to 1.9, skewed small. */
  size: Float32Array;
  /** Brightness / shimmer seed in [0, 1). */
  seed: Float32Array;
}

/** Formation-independent per-particle attributes. */
export function particleAttributes(count: number, seed: number): ParticleAttributes {
  const n = sanitiseCount(count);
  const rng = makeRng(seed ^ 0x7007);
  const size = new Float32Array(n);
  const sd = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const r = rng();
    size[i] = 0.55 + 1.35 * r * r * r;
    sd[i] = rng();
  }
  return { size, seed: sd };
}
