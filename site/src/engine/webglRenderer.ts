// three.js Points renderer. Loaded only through `await import("./webglRenderer.ts")`,
// and three itself is imported dynamically inside createWebglRenderer, so neither is
// part of the initial bundle. Morphing runs in the vertex shader from the attribute
// pairs positionA / positionB and the uniform uMorph; the CPU only swaps attribute
// references when the segment (pair of formations) changes.
import type { BufferAttribute, Points, ShaderMaterial, WebGLRenderer, PerspectiveCamera, BufferGeometry, Scene } from "three";
import { FORMATION_ORDER, generateFormation, particleAttributes, type FormationName } from "./formations.ts";
import { FORMATION_MOTION, clamp01, ease, sampleFormations } from "./morph.ts";
import { FrameLoop, LAVENDER, MAX_TILT, PEARL, type ParticleRenderer, type RendererOptions } from "./types.ts";
import { groupLayout } from "./viewLayout.ts";

export const VERTEX_SHADER = /* glsl */ `
attribute vec3 positionA;
attribute vec3 positionB;
attribute float aRoleA;
attribute float aRoleB;
attribute float aSize;
attribute float aSeed;

uniform float uTime;
uniform float uMorph;
uniform float uPixel;
uniform float uSize;
uniform float uDim;
uniform float uOrbit;
uniform float uDrift;
uniform float uAspect;
uniform float uPointerOn;
uniform vec2 uPointer;

varying float vAlpha;
varying float vMix;

float hash(float n) { return fract(sin(n * 91.3458) * 47453.5453); }

void main() {
  float m = uMorph;
  vec3 p = mix(positionA, positionB, m);
  float role = mix(aRoleA, aRoleB, m);

  // While travelling, fragments fan out and come back together.
  float w = sin(3.14159265 * m);
  vec3 j = vec3(hash(aSeed * 13.1) - 0.5, hash(aSeed * 27.7) - 0.5, hash(aSeed * 5.3) - 0.5);
  p += j * 0.85 * w;

  // Gentle drift noise, per particle.
  float ph = aSeed * 40.0;
  p += uDrift * 0.011 * vec3(sin(uTime * 0.40 + ph), cos(uTime * 0.33 + ph * 1.7), sin(uTime * 0.27 + ph * 0.6));

  // Slow orbital sway. Structured formations use a smaller amplitude so they stay readable.
  float ang = sin(uTime * 0.09) * uOrbit;
  float c = cos(ang);
  float s = sin(ang);
  p.xz = vec2(c * p.x + s * p.z, -s * p.x + c * p.z);

  vec4 mv = modelViewMatrix * vec4(p, 1.0);

  // Cursor field: push particles away from the pointer and brighten them.
  vec4 clip = projectionMatrix * mv;
  vec2 ndc = clip.xy / clip.w;
  vec2 d = ndc - uPointer;
  d.x *= uAspect;
  float dist = length(d);
  float f = uPointerOn * smoothstep(0.34, 0.0, dist);
  vec2 dir = dist > 0.0001 ? d / dist : vec2(0.0);
  dir.x /= uAspect;
  mv.xy += dir * f * 0.11 * -mv.z * 0.4;

  gl_Position = projectionMatrix * mv;

  float depth = -mv.z;
  float near = clamp(1.4 - (depth - 2.3) * 0.32, 0.0, 1.0);
  gl_PointSize = uSize * uPixel * aSize * (0.8 + role * 0.75) * (3.2 / depth) * (1.0 + f * 0.7);

  float shimmer = 0.74 + 0.26 * sin(uTime * (0.8 + aSeed * 1.4) + aSeed * 40.0);
  float base = mix(0.38, 0.72, role);
  vAlpha = base * shimmer * (0.5 + 0.5 * near) * (1.0 - uDim * 0.8) * (1.0 + f * 0.9);
  vMix = clamp(role * 0.62 + aSeed * 0.1 + f * 0.5, 0.0, 1.0);
}
`;

export const FRAGMENT_SHADER = /* glsl */ `
precision mediump float;
uniform vec3 uPearl;
uniform vec3 uLavender;
varying float vAlpha;
varying float vMix;

void main() {
  float d = length(gl_PointCoord - 0.5);
  if (d > 0.5) discard;
  float core = smoothstep(0.5, 0.0, d);
  float a = core * core + 0.25 * smoothstep(0.14, 0.0, d);
  vec3 col = mix(uLavender, uPearl, vMix);
  gl_FragColor = vec4(col, min(vAlpha * a, 0.7));
}
`;

interface FormationBuffers {
  pos: BufferAttribute;
  role: BufferAttribute;
}

export async function createWebglRenderer(opts: RendererOptions): Promise<ParticleRenderer> {
  // Destructured so the bundler can drop unused exports from the lazy chunk.
  const {
    WebGLRenderer: GLRenderer,
    Scene: SceneCtor,
    PerspectiveCamera: Camera,
    BufferGeometry: Geometry,
    BufferAttribute: Attr,
    Points: PointsCtor,
    ShaderMaterial: Material,
    Vector2,
    Color,
    AdditiveBlending,
  } = await import("three");

  const { canvas, count } = opts;
  let shaderFailed = false;
  const gl: WebGLRenderer = new GLRenderer({
    canvas,
    alpha: true,
    antialias: false,
    powerPreference: "high-performance",
    preserveDrawingBuffer: !!opts.preserveBuffer,
  });
  if (!gl.getContext()) throw new Error("webgl unavailable");
  gl.debug.onShaderError = () => {
    shaderFailed = true;
  };
  gl.setClearColor(0x000000, 0);

  const scene: Scene = new SceneCtor();
  const camera: PerspectiveCamera = new Camera(40, 1, 0.1, 20);
  camera.position.set(0, 0, 3.2);

  const attrs = particleAttributes(count, opts.seed);
  const buffers = new Map<FormationName, FormationBuffers>();
  for (const name of FORMATION_ORDER) {
    const f = generateFormation(name, count, opts.seed);
    const roles = new Float32Array(count);
    for (let i = 0; i < count; i++) roles[i] = f.roles[i] / 2;
    buffers.set(name, { pos: new Attr(f.positions, 3), role: new Attr(roles, 1) });
  }

  const geometry: BufferGeometry = new Geometry();
  const first = buffers.get("constellation") as FormationBuffers;
  geometry.setAttribute("position", first.pos);
  geometry.setAttribute("positionA", first.pos);
  geometry.setAttribute("positionB", first.pos);
  geometry.setAttribute("aRoleA", first.role);
  geometry.setAttribute("aRoleB", first.role);
  geometry.setAttribute("aSize", new Attr(attrs.size, 1));
  geometry.setAttribute("aSeed", new Attr(attrs.seed, 1));

  const material: ShaderMaterial = new Material({
    vertexShader: VERTEX_SHADER,
    fragmentShader: FRAGMENT_SHADER,
    transparent: true,
    depthWrite: false,
    depthTest: false,
    blending: AdditiveBlending,
    uniforms: {
      uTime: { value: 0 },
      uMorph: { value: 0 },
      uPixel: { value: opts.dpr },
      uSize: { value: 3 },
      uDim: { value: 0 },
      uOrbit: { value: 0.4 },
      uDrift: { value: 1 },
      uAspect: { value: 1.6 },
      uPointerOn: { value: 0 },
      uPointer: { value: new Vector2(0, 0) },
      uPearl: { value: new Color().setRGB(PEARL[0], PEARL[1], PEARL[2]) },
      uLavender: { value: new Color().setRGB(LAVENDER[0], LAVENDER[1], LAVENDER[2]) },
    },
  });

  const points: Points = new PointsCtor(geometry, material);
  points.frustumCulled = false;
  scene.add(points);

  let width = 1;
  let height = 1;
  let pair: [FormationName, FormationName] = ["constellation", "constellation"];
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
  let lost = false;

  const u = material.uniforms;

  function layout(): void {
    const aspect = width / Math.max(1, height);
    const g = groupLayout(aspect);
    points.scale.set(g.sx, g.sy, g.sz);
    points.position.x = g.ox;
    u.uAspect.value = aspect;
    // Portrait screens get larger dots so the field does not read as faint.
    u.uSize.value = Math.max(2.2, 4.2 * (height / 900)) * (aspect < 1.15 ? 1.45 : 1);
  }

  function applyProgress(p: number): void {
    const s = sampleFormations(p);
    if (pair[0] !== s.a || pair[1] !== s.b) {
      pair = [s.a, s.b];
      const A = buffers.get(s.a) as FormationBuffers;
      const B = buffers.get(s.b) as FormationBuffers;
      geometry.setAttribute("positionA", A.pos);
      geometry.setAttribute("position", A.pos);
      geometry.setAttribute("positionB", B.pos);
      geometry.setAttribute("aRoleA", A.role);
      geometry.setAttribute("aRoleB", B.role);
    }
    const e = ease(s.t);
    u.uMorph.value = e;
    const ma = FORMATION_MOTION[s.a];
    const mb = FORMATION_MOTION[s.b];
    u.uOrbit.value = ma.orbit + (mb.orbit - ma.orbit) * e;
    u.uDrift.value = ma.drift + (mb.drift - ma.drift) * e;
  }

  function draw(timeMs: number): void {
    if (disposed || lost) return;
    const dt = lastT ? Math.min(0.1, (timeMs - lastT) / 1000) : 0.016;
    lastT = timeMs;
    shown += (target - shown) * (1 - Math.exp(-dt * 7));
    if (Math.abs(target - shown) < 1e-4) shown = target;
    applyProgress(shown);
    dimShown += (dim - dimShown) * (1 - Math.exp(-dt * 4));
    u.uDim.value = dimShown;
    const k = 1 - Math.exp(-dt * 4);
    pointerShown.x += (pointerTarget.x - pointerShown.x) * k;
    pointerShown.y += (pointerTarget.y - pointerShown.y) * k;
    pointerShown.on += ((pointerTarget.on ? 1 : 0) - pointerShown.on) * k;
    u.uPointer.value.set(pointerShown.x, pointerShown.y);
    u.uPointerOn.value = opts.pointer ? pointerShown.on : 0;
    orbitShown += (orbit - orbitShown) * (1 - Math.exp(-dt * 6));
    if (Math.abs(orbit - orbitShown) < 1e-4) orbitShown = orbit;
    // Parallax tilt, at most MAX_TILT (6 degrees), plus the scroll-driven yaw.
    points.rotation.y = pointerShown.x * MAX_TILT * (opts.pointer ? 1 : 0) + orbitShown;
    points.rotation.x = -pointerShown.y * MAX_TILT * (opts.pointer ? 1 : 0);
    u.uTime.value = timeMs / 1000;
    gl.render(scene, camera);
  }

  const loop = new FrameLoop(draw, canvas);
  const onLost = (ev: Event): void => {
    ev.preventDefault();
    lost = true;
    loop.stop();
    opts.onContextLost?.();
  };
  canvas.addEventListener("webglcontextlost", onLost);

  const api: ParticleRenderer = {
    kind: "webgl",
    get running() {
      return loop.running;
    },
    setProgress(p) {
      target = clamp01(p);
      if (!loop.running) {
        shown = target;
        draw(performance.now());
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
    resize(w, h, dpr) {
      if (disposed) return;
      width = Math.max(1, Math.floor(w));
      height = Math.max(1, Math.floor(h));
      gl.setPixelRatio(dpr);
      gl.setSize(width, height, false);
      u.uPixel.value = dpr;
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      layout();
    },
    renderOnce() {
      shown = target;
      dimShown = dim;
      orbitShown = orbit;
      draw(performance.now());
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
      canvas.removeEventListener("webglcontextlost", onLost);
      geometry.dispose();
      material.dispose();
      gl.dispose();
      gl.forceContextLoss();
    },
  };

  api.resize(canvas.clientWidth || window.innerWidth, canvas.clientHeight || window.innerHeight, opts.dpr);
  applyProgress(0);
  draw(performance.now());
  if (shaderFailed) {
    api.dispose();
    throw new Error("shader compile failed");
  }
  return api;
}

export default createWebglRenderer;
