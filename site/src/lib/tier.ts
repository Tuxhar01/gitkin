export type DeviceTier = "high" | "mid" | "low" | "mobile";
export type RendererKind = "webgl" | "canvas2d" | "static";

export interface DeviceSignals {
  hardwareConcurrency?: number;
  deviceMemory?: number;
  width: number;
  height: number;
  dpr: number;
  reducedMotion: boolean;
  webgl: boolean;
}

export interface TierConfig {
  tier: DeviceTier;
  particles: number;
  dpr: number;
  renderer: RendererKind;
  /** Cursor field and parallax. */
  pointer: boolean;
}

export const TIER_PARTICLES: Record<DeviceTier, number> = { high: 6000, mid: 3000, low: 1200, mobile: 900 };
export const CANVAS2D_PARTICLES = { desktop: 1400, small: 800 } as const;
export const STATIC_PARTICLES = 1400;

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

export function classifyTier(s: Pick<DeviceSignals, "hardwareConcurrency" | "deviceMemory" | "width">): DeviceTier {
  if (!finite(s.width) || s.width < 768) return "mobile";
  const cores = finite(s.hardwareConcurrency) && s.hardwareConcurrency > 0 ? s.hardwareConcurrency : 4;
  const mem = finite(s.deviceMemory) && s.deviceMemory > 0 ? s.deviceMemory : undefined;
  if (cores <= 2 || (mem !== undefined && mem <= 2)) return "low";
  if (cores >= 8 && (mem === undefined || mem >= 8)) return "high";
  return "mid";
}

export function selectTier(s: DeviceSignals): TierConfig {
  const tier = classifyTier(s);
  const desktop = tier === "high" || tier === "mid" || tier === "low";
  const rawDpr = finite(s.dpr) && s.dpr >= 1 ? s.dpr : 1;
  const dprCap = tier === "high" ? 2 : 1.5;
  const dpr = Math.min(rawDpr, dprCap);
  const pointer = desktop;

  if (s.reducedMotion) {
    return { tier, particles: desktop ? STATIC_PARTICLES : TIER_PARTICLES.mobile, dpr: Math.min(dpr, 1.5), renderer: "static", pointer: false };
  }
  if (!s.webgl) {
    return {
      tier,
      particles: desktop ? CANVAS2D_PARTICLES.desktop : CANVAS2D_PARTICLES.small,
      dpr: Math.min(dpr, 1.5),
      renderer: "canvas2d",
      pointer,
    };
  }
  return { tier, particles: TIER_PARTICLES[tier], dpr, renderer: "webgl", pointer };
}

/** Reads the signals from the browser; kept separate so selectTier stays pure. */
export function readDeviceSignals(win: Window = window, webgl = detectWebgl()): DeviceSignals {
  const nav = win.navigator as Navigator & { deviceMemory?: number };
  return {
    hardwareConcurrency: nav.hardwareConcurrency,
    deviceMemory: nav.deviceMemory,
    width: win.innerWidth,
    height: win.innerHeight,
    dpr: win.devicePixelRatio || 1,
    reducedMotion: win.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false,
    webgl,
  };
}

export function detectWebgl(): boolean {
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    if (!gl) return false;
    (gl as WebGLRenderingContext).getExtension("WEBGL_lose_context")?.loseContext();
    return true;
  } catch {
    return false;
  }
}
