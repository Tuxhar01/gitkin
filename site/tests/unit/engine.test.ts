import { describe, expect, it } from "vitest";
import fc from "fast-check";
import {
  FORMATION_ORDER,
  evidenceLayout,
  evidenceSvgPoints,
  generateFormation,
  particleAttributes,
  resolveFormationName,
  type FormationName,
} from "../../src/engine/formations.ts";
import { ease, morph, sampleFormations, sequencePosition } from "../../src/engine/morph.ts";

const NAMES = fc.constantFrom(...FORMATION_ORDER);
const RUNS = { numRuns: 100 };

describe("formations", () => {
  // Feature: necrocommit, Property 51: Formations are deterministic, fixed-length and finite
  // Validates: Requirements 86.5, 88.10
  it("property: deterministic, length 3*count, finite and within [-1, 1]", () => {
    fc.assert(
      fc.property(NAMES, fc.integer({ min: 1, max: 6000 }), fc.integer({ min: -1_000_000, max: 1_000_000 }), (name, count, seed) => {
        const a = generateFormation(name, count, seed);
        const b = generateFormation(name, count, seed);
        expect(a.positions.length).toBe(count * 3);
        expect(a.roles.length).toBe(count);
        expect(Array.from(b.positions)).toEqual(Array.from(a.positions));
        let ok = true;
        for (const v of a.positions) if (!Number.isFinite(v) || Math.abs(v) > 1) ok = false;
        expect(ok).toBe(true);
      }),
      RUNS,
    );
  }, 60_000);

  it("different seeds give different dust", () => {
    const a = generateFormation("constellation", 800, 1).positions;
    const b = generateFormation("constellation", 800, 2).positions;
    expect(Array.from(a)).not.toEqual(Array.from(b));
  });

  it("every formation has nodes and dust, and exposes node anchors", () => {
    for (const name of FORMATION_ORDER) {
      const f = generateFormation(name, 3000, 7);
      expect(f.roles.some((r) => r === 2)).toBe(true);
      expect(f.roles.some((r) => r === 0)).toBe(true);
      expect(f.nodes.length).toBeGreaterThan(0);
    }
  });

  it("per-particle attributes are deterministic and in range", () => {
    const a = particleAttributes(500, 3);
    const b = particleAttributes(500, 3);
    expect(Array.from(a.size)).toEqual(Array.from(b.size));
    expect(a.size.every((v) => v > 0.5 && v < 2)).toBe(true);
    expect(a.seed.every((v) => v >= 0 && v < 1)).toBe(true);
  });

  it("evidence layout exposes lane nodes that map into an SVG viewBox", () => {
    const layout = evidenceLayout();
    expect(layout.nodes.length).toBe(layout.laneY.length * 8);
    const pts = evidenceSvgPoints(480, 300, 20);
    for (const p of pts) {
      expect(p.x).toBeGreaterThanOrEqual(20);
      expect(p.x).toBeLessThanOrEqual(460);
      expect(p.y).toBeGreaterThanOrEqual(20);
      expect(p.y).toBeLessThanOrEqual(280);
    }
  });

  it("resolves chapter formation names", () => {
    expect(resolveFormationName("branches")).toBe("evidence");
    expect(resolveFormationName("nonsense")).toBeNull();
  });
});

describe("morph", () => {
  const arr = (n: number): fc.Arbitrary<Float32Array> =>
    fc.array(fc.float({ min: -1, max: 1, noNaN: true }), { minLength: n, maxLength: n }).map((x) => Float32Array.from(x));
  const pair = fc.integer({ min: 0, max: 60 }).chain((n) => fc.tuple(arr(n * 3), arr(n * 3)));

  // Feature: necrocommit, Property 52: Morph interpolation is bounded and keeps length
  // Validates: Requirements 88.9, 88.10
  it("property: bounded between endpoints, keeps length, exact at the ends", () => {
    fc.assert(
      fc.property(pair, fc.double({ min: -3, max: 4, noNaN: true }), ([a, b], t) => {
        const out = morph(a, b, t);
        expect(out.length).toBe(a.length);
        for (let i = 0; i < a.length; i++) {
          const lo = Math.min(a[i], b[i]) - 1e-6;
          const hi = Math.max(a[i], b[i]) + 1e-6;
          expect(Number.isFinite(out[i])).toBe(true);
          expect(out[i]).toBeGreaterThanOrEqual(lo);
          expect(out[i]).toBeLessThanOrEqual(hi);
        }
        expect(Array.from(morph(a, b, 0))).toEqual(Array.from(a));
        expect(Array.from(morph(a, b, 1))).toEqual(Array.from(b));
        expect(Array.from(morph(a, b, -5))).toEqual(Array.from(a));
        expect(Array.from(morph(a, b, 5))).toEqual(Array.from(b));
      }),
      RUNS,
    );
  });

  it("writes into a provided output buffer", () => {
    const a = new Float32Array([0, 0, 0]);
    const b = new Float32Array([1, 2, 3]);
    const out = new Float32Array(3);
    expect(morph(a, b, 0.5, out)).toBe(out);
    expect(out[0]).toBeCloseTo(0.5);
    expect(ease(0.5)).toBe(0.5);
  });

  // Feature: necrocommit, Property 53: Scroll progress is clamped and monotonic
  // Validates: Requirements 88.4, 88.5, 89.1
  it("property: sampleFormations clamps progress and is monotonic in sequence position", () => {
    fc.assert(
      fc.property(fc.double({ min: -5, max: 6, noNaN: true }), fc.double({ min: -5, max: 6, noNaN: true }), (x, y) => {
        const [p1, p2] = x <= y ? [x, y] : [y, x];
        const s1 = sampleFormations(p1);
        const s2 = sampleFormations(p2);
        for (const s of [s1, s2]) {
          expect(s.t).toBeGreaterThanOrEqual(0);
          expect(s.t).toBeLessThanOrEqual(1);
          expect(s.index).toBeGreaterThanOrEqual(0);
          expect(s.index).toBeLessThanOrEqual(FORMATION_ORDER.length - 2);
          expect(FORMATION_ORDER.indexOf(s.b)).toBe(FORMATION_ORDER.indexOf(s.a) + 1);
        }
        expect(s1.index).toBeLessThanOrEqual(s2.index);
        expect(sequencePosition(s1)).toBeLessThanOrEqual(sequencePosition(s2) + 1e-9);
      }),
      RUNS,
    );
  });

  it("maps the keyframes to the chapter formations", () => {
    const at = (p: number): [FormationName, FormationName, number] => {
      const s = sampleFormations(p);
      return [s.a, s.b, s.t];
    };
    expect(at(0)).toEqual(["constellation", "scatter", 0]);
    expect(at(0.5)).toEqual(["waveform", "evidence", 0]);
    expect(at(1)).toEqual(["evidence", "frame", 1]);
    expect(at(-1)[0]).toBe("constellation");
    expect(at(Number.NaN)[2]).toBe(0);
  });
});
