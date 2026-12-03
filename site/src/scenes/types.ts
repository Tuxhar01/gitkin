import type { gsap } from "gsap";
import type { ScrollTrigger } from "gsap/ScrollTrigger";
import type { ScenePlan } from "./plan.ts";

export type Gsap = typeof gsap;
export type ScrollTriggerStatic = typeof ScrollTrigger;
export type ScrollTriggerInstance = InstanceType<typeof ScrollTrigger>;

/** The parts of the particle field that scenes drive. */
export interface SceneField {
  setProgress(p: number): void;
  setDim(v: number): void;
  setOrbit(rad: number): void;
}

export interface SceneCtx {
  gsap: Gsap;
  ST: ScrollTriggerStatic;
  doc: Document;
  win: Window;
  field: SceneField | null;
  plan: ScenePlan;
  /** True for ?p= / ?formation= debug URLs: the field keeps the fixed progress. */
  fixedProgress: boolean;
  /** Recomputes Stage visibility from the scroll position; called on every ScrollTrigger refresh. */
  syncStage?: () => void;
  navHeight: number;
  /** Pin triggers by section id, filled by the scenes and read by the progress driver. */
  pins: Map<string, ScrollTriggerInstance>;
  /** Split words in place and remember how to put the original markup back. */
  split(el: HTMLElement, opts?: { mask?: boolean }): HTMLElement[];
  /** Resolve a CSS custom property from :root. */
  token(name: string): string;
}

export const q = <T extends Element = HTMLElement>(root: ParentNode, sel: string): T | null => root.querySelector<T>(sel);
export const qa = <T extends Element = HTMLElement>(root: ParentNode, sel: string): T[] => Array.from(root.querySelectorAll<T>(sel));

/** Shared pin settings: native scroll, pin spacing on, measured again on every refresh. */
export function pinVars(c: SceneCtx, scene: Element, viewports: number): Record<string, unknown> {
  return {
    trigger: scene,
    start: `top top+=${c.navHeight}`,
    end: () => `+=${Math.round(c.win.innerHeight * viewports)}`,
    pin: true,
    pinSpacing: true,
    anticipatePin: 1,
    invalidateOnRefresh: true,
  };
}
