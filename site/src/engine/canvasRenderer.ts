// Canvas2D fallback with the same API as the WebGL renderer: a CPU projection of the same
// formations, soft sprite dots, and a loop that pauses when hidden or offscreen.
import { FORMATION_ORDER, generateFormation, particleAttributes, type Formation, type FormationName } from "./formations.ts";
import { FORMATION_MOTION, clamp01, ease, sampleFormations } from "./morph.ts";
import { FrameLoop, LAVENDER, MAX_TILT, PEARL, type ParticleRenderer, type RendererOptions } from "./types.ts";
import { groupLayout } from "./viewLayout.ts";

const FOV_TAN = Math.tan((40 * Math.PI) / 360);
const CAM_Z = 3.2;

function makeSprite(rgb: readonly number[]): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d");
  if (g) {
    const r = Math.round(rgb[0] * 255);
    const gg = Math.round(rgb[1] * 255);
    const b = Math.round(rgb[2] * 255);
    const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    grad.addColorStop(0, `rgba(${r},${gg},${b},1)`);
    grad.addColorStop(0.18, `rgba(${r},${gg},${b},0.7)`);
    grad.addColorStop(0.5, `rgba(${r},${gg},${b},0.16)`);
    grad.addColorStop(1, `rgba(${r},${gg},${b},0)`);
    g.fillStyle = grad;
    g.fillRect(0, 0, 64, 64);
  }
  return c;
}

export function createCanvasRenderer(opts: RendererOptions): ParticleRenderer {
  const { canvas, count } = opts;
  const ctx = canvas.getContext("2d", { alpha: true });
  if (!ctx) throw new Error("2d context unavailable");

  const formations = new Map<FormationName, Formation>();
  for (const n of FORMATION_ORDER) formations.set(n, generateFormation(n, count, opts.seed));
  const attrs = particleAttributes(count, opts.seed);
  const lavender = makeSprite(LAVENDER);
  const pearl = makeSprite(PEARL);

  let width = 1;
  let height = 1;
  let dpr = opts.dpr;
  let target = 0;
  let shown = 0;
  let dim = 0;
  let dimShown = 0;
  let orbit = 0;
  let orbitShown = 0;
  const pointerTarget = { x: 0, y: 0, on: false };
  const pointerShown = { x: 0, y: 0, on: 0 };
  let lastT = 0;
  let disposed = false;

  function drawFrame(timeMs: number): void {
    if (disposed) return;
    const dt = lastT ? Math.min(0.1, (timeMs - lastT) / 1000) : 0.016;
    lastT = timeMs;
    shown += (target - shown) * (1 - Math.exp(-dt * 7));
    if (Math.abs(target - shown) < 1e-4) shown = target;
    dimShown += (dim - dimShown) * (1 - Math.exp(-dt * 4));
    orbitShown += (orbit - orbitShown) * (1 - Math.exp(-dt * 6));
    if (Math.abs(orbit - orbitShown) < 1e-4) orbitShown = orbit;
    const k = 1 - Math.exp(-dt * 4);
    pointerShown.x += (pointerTarget.x - pointerShown.x) * k;
    pointerShown.y += (pointerTarget.y - pointerShown.y) * k;
    pointerShown.on += ((pointerTarget.on ? 1 : 0) - pointerShown.on) * k;
    paint(timeMs / 1000);
  }

  function paint(time: number): void {
    const s = sampleFormations(shown);
    const A = formations.get(s.a) as Formation;
    const B = formations.get(s.b) as Formation;
    const e = ease(s.t);
    const w = Math.sin(Math.PI * e);
    const ma = FORMATION_MOTION[s.a];
    const mb = FORMATION_MOTION[s.b];
    const orbit = ma.orbit + (mb.orbit - ma.orbit) * e;
    const drift = ma.drift + (mb.drift - ma.drift) * e;
    const ang = Math.sin(time * 0.09) * orbit;
    const ca = Math.cos(ang);
    const sa = Math.sin(ang);

    const aspect = width / height;
    const { sx, sy, sz, ox } = groupLayout(aspect);
    const tiltOn = opts.pointer ? 1 : 0;
    const ry = pointerShown.x * MAX_TILT * tiltOn + orbitShown;
    const rx = -pointerShown.y * MAX_TILT * tiltOn;
    const cy = Math.cos(ry), sy_ = Math.sin(ry), cx = Math.cos(rx), sx_ = Math.sin(rx);
    const baseSize = Math.max(2.2, 4.2 * (height / 900)) * 1.9 * (aspect < 1.15 ? 1.45 : 1);
    const pa = A.positions;
    const pb = B.positions;
    const pxOn = opts.pointer ? pointerShown.on : 0;

    ctx!.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx!.clearRect(0, 0, width, height);
    ctx!.globalCompositeOperation = "lighter";

    for (let i = 0; i < count; i++) {
      const i3 = i * 3;
      const seed = attrs.seed[i];
      const ph = seed * 40;
      const h1 = Math.sin(seed * 13.1 * 91.3458) * 47453.5453;
      const h2 = Math.sin(seed * 27.7 * 91.3458) * 47453.5453;
      const h3 = Math.sin(seed * 5.3 * 91.3458) * 47453.5453;
      let x = pa[i3] + (pb[i3] - pa[i3]) * e + (h1 - Math.floor(h1) - 0.5) * 0.85 * w;
      let y = pa[i3 + 1] + (pb[i3 + 1] - pa[i3 + 1]) * e + (h2 - Math.floor(h2) - 0.5) * 0.85 * w;
      let z = pa[i3 + 2] + (pb[i3 + 2] - pa[i3 + 2]) * e + (h3 - Math.floor(h3) - 0.5) * 0.85 * w;
      const d = drift * 0.011;
      x += d * Math.sin(time * 0.4 + ph);
      y += d * Math.cos(time * 0.33 + ph * 1.7);
      z += d * Math.sin(time * 0.27 + ph * 0.6);
      const ox2 = ca * x + sa * z;
      z = -sa * x + ca * z;
      x = ox2;
      // Scale, tilt, translate, then perspective.
      x *= sx; y *= sy; z *= sz;
      const x1 = cy * x + sy_ * z;
      const z1 = -sy_ * x + cy * z;
      const y1 = cx * y - sx_ * z1;
      const z2 = sx_ * y + cx * z1;
      let X = x1 + ox;
      let Y = y1;
      const depth = CAM_Z - z2;
      let ndcx = X / (depth * FOV_TAN * aspect);
      let ndcy = Y / (depth * FOV_TAN);

      const role = (A.roles[i] + (B.roles[i] - A.roles[i]) * e) / 2;
      let f = 0;
      if (pxOn > 0.001) {
        let dx = (ndcx - pointerShown.x) * aspect;
        let dy = ndcy - pointerShown.y;
        const dist = Math.hypot(dx, dy);
        const t = clamp01(1 - dist / 0.34);
        f = pxOn * t * t * (3 - 2 * t);
        if (f > 0 && dist > 1e-4) {
          dx /= dist; dy /= dist;
          ndcx += (dx / aspect) * f * 0.11 * 0.4 * depth / (depth * FOV_TAN * aspect) * 1;
          ndcy += dy * f * 0.11 * 0.4 / FOV_TAN;
        }
      }
      X = (ndcx * 0.5 + 0.5) * width;
      Y = (1 - (ndcy * 0.5 + 0.5)) * height;
      const near = clamp01(1.4 - (depth - 2.3) * 0.32);
      const shimmer = 0.74 + 0.26 * Math.sin(time * (0.8 + seed * 1.4) + seed * 40);
      const base = 0.42 + 0.53 * role;
      const alpha = Math.min(1, base * shimmer * (0.5 + 0.5 * near) * (1 - dimShown * 0.8) * (1 + f * 0.9));
      const size = baseSize * attrs.size[i] * (0.8 + role) * (CAM_Z / depth) * (1 + f * 0.7);
      ctx!.globalAlpha = alpha;
      const hot = role * 0.62 + seed * 0.1 + f * 0.5 > 0.55;
      ctx!.drawImage(hot ? pearl : lavender, X - size / 2, Y - size / 2, size, size);
    }
    ctx!.globalAlpha = 1;
    ctx!.globalCompositeOperation = "source-over";
  }

  const loop = new FrameLoop(drawFrame, canvas);

  return {
    kind: "canvas2d",
    get running() {
      return loop.running;
    },
    setProgress(p) {
      target = clamp01(p);
      if (!loop.running) {
        shown = target;
        drawFrame(performance.now());
      }
    },
    setPointer(x, y) {
      pointerTarget.x = Math.max(-1, Math.min(1, x));
      pointerTarget.y = Math.max(-1, Math.min(1, y));
      pointerTarget.on = true;
    },
    setDim(v) {
      dim = clamp01(v);
      if (!loop.running) dimShown = dim;
    },
    setOrbit(rad) {
      orbit = Number.isFinite(rad) ? Math.max(-3.2, Math.min(3.2, rad)) : 0;
      if (!loop.running) orbitShown = orbit;
    },
    resize(w, h, ratio) {
      width = Math.max(1, Math.floor(w));
      height = Math.max(1, Math.floor(h));
      dpr = ratio;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
    },
    renderOnce() {
      shown = target;
      dimShown = dim;
      drawFrame(performance.now());
    },
    start() {
      loop.start();
    },
    pause() {
      loop.stop();
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      loop.dispose();
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    },
  };
}

export default createCanvasRenderer;
