export interface ParticleRenderer {
  readonly kind: "webgl" | "canvas2d";
  /** True while the rAF loop is scheduled (read-only; for the controller and tests). */
  readonly running?: boolean;
  /** Global scroll progress 0..1 across the chapter keyframes. */
  setProgress(p: number): void;
  /** Pointer in normalised device coordinates: x right, y up, both -1..1. */
  setPointer(x: number, y: number): void;
  /** 0..1: how far to dim the field (text-heavy chapters). */
  setDim(v: number): void;
  /** Extra yaw of the whole group in radians (scroll-driven camera orbit). Optional. */
  setOrbit?(rad: number): void;
  resize(width: number, height: number, dpr: number): void;
  /** Draw exactly one frame. */
  renderOnce(): void;
  /** Start the rAF loop (runs only while the tab and canvas are visible). */
  start(): void;
  pause(): void;
  dispose(): void;
}

export interface RendererOptions {
  canvas: HTMLCanvasElement;
  count: number;
  dpr: number;
  seed: number;
  /** Cursor field and parallax. */
  pointer: boolean;
  /** Keep the drawing buffer so tests can read pixels. */
  preserveBuffer?: boolean;
  /** Called once if the GL context is lost; the controller then falls back. */
  onContextLost?: () => void;
}

export type RendererFactory = (opts: RendererOptions) => Promise<ParticleRenderer> | ParticleRenderer;

/** Shared look constants. */
export const PEARL = [0.9608, 0.9608, 0.9686] as const; // #F5F5F7
export const LAVENDER = [0.6314, 0.5412, 0.8863] as const; // #A18AE2
export const MAX_TILT = (6 * Math.PI) / 180;
export const DEFAULT_SEED = 20260;

/** Runs `tick` on rAF only while `shouldRun()` holds; shared by both renderers. */
export class FrameLoop {
  private raf = 0;
  private wanted = false;
  private visible = true;
  private inView = true;
  private io: IntersectionObserver | null = null;
  private readonly onVis = (): void => this.sync();

  private readonly tick: (timeMs: number) => void;

  constructor(tick: (timeMs: number) => void, target: Element) {
    this.tick = tick;
    document.addEventListener("visibilitychange", this.onVis);
    if (typeof IntersectionObserver !== "undefined") {
      this.io = new IntersectionObserver((entries) => {
        const last = entries[entries.length - 1];
        if (last) {
          this.inView = last.isIntersecting;
          this.sync();
        }
      });
      this.io.observe(target);
    }
  }

  start(): void {
    this.wanted = true;
    this.sync();
  }

  stop(): void {
    this.wanted = false;
    this.sync();
  }

  get running(): boolean {
    return this.raf !== 0;
  }

  dispose(): void {
    this.wanted = false;
    this.sync();
    document.removeEventListener("visibilitychange", this.onVis);
    this.io?.disconnect();
    this.io = null;
  }

  private sync(): void {
    this.visible = !document.hidden;
    const should = this.wanted && this.visible && this.inView;
    if (should && !this.raf) {
      const frame = (t: number): void => {
        this.raf = requestAnimationFrame(frame);
        this.tick(t);
      };
      this.raf = requestAnimationFrame(frame);
    } else if (!should && this.raf) {
      cancelAnimationFrame(this.raf);
      this.raf = 0;
    }
  }
}
