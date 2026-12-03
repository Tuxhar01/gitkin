// Controller: picks the tier, lazy-loads a renderer and mounts it into the stage.
// Fallback chain: webgl -> canvas2d -> static SVG.
import { readDeviceSignals, selectTier, type DeviceSignals, type TierConfig } from "../lib/tier.ts";
import { FORMATION_ORDER, resolveFormationName } from "./formations.ts";
import { createStaticElement } from "./staticFallback.ts";
import { DEFAULT_SEED, type ParticleRenderer, type RendererFactory } from "./types.ts";

export type FieldMode = "webgl" | "canvas2d" | "static" | "svg";

export interface ParticleField {
  /** What is on screen: a live renderer, a single static frame, or the SVG composition. */
  readonly mode: FieldMode;
  readonly tier: TierConfig;
  setProgress(p: number): void;
  setDim(v: number): void;
  /** Scroll-driven yaw of the whole formation, in radians. */
  setOrbit(rad: number): void;
  /**
   * Pause (false) or resume (true) the render loop, e.g. while the Stage is hidden. Values set
   * while paused are kept and applied on resume. Combined with the tab and viewport pauses by AND.
   */
  setActive(active: boolean): void;
  /** True while the rAF loop is scheduled. Read-only, for tests and debugging. */
  readonly rendering: boolean;
  destroy(): void;
}

export interface Loaders {
  webgl: () => Promise<RendererFactory>;
  canvas2d: () => Promise<RendererFactory>;
}

export interface FieldOptions {
  stage: HTMLElement;
  signals?: DeviceSignals;
  loaders?: Loaders;
  seed?: number;
  /** Preserve the drawing buffer and honour ?p= / ?formation= (tests and screenshots). */
  debug?: boolean;
  initialProgress?: number;
}

const defaultLoaders: Loaders = {
  webgl: async () => (await import("./webglRenderer.ts")).createWebglRenderer,
  canvas2d: async () => (await import("./canvasRenderer.ts")).createCanvasRenderer,
};

/** Reads ?p=0.6 or ?formation=evidence. Harmless when absent. */
export function progressFromQuery(search: string): number | null {
  const q = new URLSearchParams(search);
  const p = q.get("p");
  if (p !== null && p.trim() !== "" && Number.isFinite(Number(p))) return Math.min(1, Math.max(0, Number(p)));
  const f = q.get("formation");
  const name = f ? resolveFormationName(f) : null;
  if (name) return FORMATION_ORDER.indexOf(name) / (FORMATION_ORDER.length - 1);
  return null;
}

type Step = "webgl" | "canvas2d";

export async function createParticleField(options: FieldOptions): Promise<ParticleField> {
  const { stage } = options;
  const loaders = options.loaders ?? defaultLoaders;
  const signals = options.signals ?? readDeviceSignals();
  const tier = selectTier(signals);
  const seed = options.seed ?? DEFAULT_SEED;
  const root = document.documentElement;

  let renderer: ParticleRenderer | null = null;
  let mode: FieldMode = "svg";
  let progress = options.initialProgress ?? 0;
  let dim = 0;
  let orbit = 0;
  let destroyed = false;
  let active = true;
  let canvasUsed = false;
  let activeCanvas: HTMLCanvasElement | null = null;

  const freshCanvas = (): HTMLCanvasElement => {
    const existing = stage.querySelector<HTMLCanvasElement>("canvas");
    if (existing && !canvasUsed) {
      canvasUsed = true;
      activeCanvas = existing;
      return existing;
    }
    const c = document.createElement("canvas");
    c.id = "particle-canvas";
    if (existing) existing.replaceWith(c);
    else stage.prepend(c);
    canvasUsed = true;
    activeCanvas = c;
    return c;
  };

  const size = (): { w: number; h: number } => ({
    w: stage.clientWidth || window.innerWidth,
    h: stage.clientHeight || window.innerHeight,
  });

  const showSvg = (): void => {
    activeCanvas?.remove();
    activeCanvas = null;
    stage.querySelectorAll(".stage-fallback").forEach((n) => n.remove());
    stage.append(createStaticElement());
    root.classList.remove("engine-ready");
    renderer = null;
    mode = "svg";
  };

  async function tryStep(step: Step, loop: boolean): Promise<boolean> {
    const canvas = freshCanvas();
    try {
      const factory = await (step === "webgl" ? loaders.webgl() : loaders.canvas2d());
      const { w, h } = size();
      const r = await factory({
        canvas,
        count: step === "webgl" ? tier.particles : Math.min(tier.particles, 1400),
        dpr: tier.dpr,
        seed,
        pointer: tier.pointer,
        preserveBuffer: !!options.debug,
        onContextLost: () => {
          if (destroyed || renderer !== r) return;
          void switchTo(["canvas2d"], loop);
        },
      });
      if (destroyed) {
        r.dispose();
        return true;
      }
      r.resize(w, h, tier.dpr);
      r.setDim(dim);
      r.setOrbit?.(orbit);
      r.setProgress(progress);
      if (!loop) r.renderOnce();
      else if (active) r.start();
      renderer = r;
      mode = loop ? step : "static";
      root.classList.add("engine-ready");
      stage.querySelectorAll(".stage-fallback").forEach((n) => n.remove());
      return true;
    } catch {
      // Renderer unavailable; the next step in the chain takes over. No console output.
      return false;
    }
  }

  async function switchTo(steps: Step[], loop: boolean): Promise<void> {
    renderer?.dispose();
    renderer = null;
    for (const step of steps) {
      if (await tryStep(step, loop)) return;
    }
    if (!destroyed) showSvg();
  }

  const loop = tier.renderer !== "static";
  const chain: Step[] = tier.renderer === "webgl" ? ["webgl", "canvas2d"] : ["canvas2d"];
  await switchTo(chain, loop);

  const onResize = (): void => {
    const { w, h } = size();
    renderer?.resize(w, h, tier.dpr);
    if (renderer && !loop) renderer.renderOnce();
  };
  const onPointer = (e: PointerEvent): void => {
    renderer?.setPointer((e.clientX / window.innerWidth) * 2 - 1, 1 - (e.clientY / window.innerHeight) * 2);
  };
  window.addEventListener("resize", onResize);
  if (tier.pointer) window.addEventListener("pointermove", onPointer, { passive: true });

  return {
    get mode() {
      return mode;
    },
    tier,
    setProgress(p) {
      progress = Math.min(1, Math.max(0, Number.isFinite(p) ? p : 0));
      // Reduced motion draws one frame and never scrubs.
      if (loop && active) renderer?.setProgress(progress);
    },
    setDim(v) {
      dim = Math.min(1, Math.max(0, Number.isFinite(v) ? v : 0));
      if (loop && active) renderer?.setDim(dim);
    },
    setOrbit(rad) {
      orbit = Number.isFinite(rad) ? rad : 0;
      if (loop && active) renderer?.setOrbit?.(orbit);
    },
    get rendering() {
      return !!renderer?.running;
    },
    setActive(next) {
      if (next === active) return;
      active = next;
      const r = renderer;
      // Reduced motion (single frame) and the SVG fallback have no loop to pause.
      if (!r || !loop || destroyed) return;
      if (!active) {
        r.pause();
        return;
      }
      // Resume: bring the renderer to the current state first, then restart the loop.
      r.setDim(dim);
      r.setOrbit?.(orbit);
      r.setProgress(progress);
      r.start();
    },
    destroy() {
      destroyed = true;
      window.removeEventListener("resize", onResize);
      window.removeEventListener("pointermove", onPointer);
      renderer?.dispose();
      renderer = null;
    },
  };
}
