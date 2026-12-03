import { conversationScene } from "./conversation.ts";
import { progressDriver } from "./driver.ts";
import { evidenceScene } from "./evidence.ts";
import { forgottenScene } from "./forgotten.ts";
import { heroScrollOut } from "./hero.ts";
import { howScene } from "./how.ts";
import { kinScene } from "./kin.ts";
import { memoryScene } from "./memory.ts";
import { planScenes, WIDE_QUERY } from "./plan.ts";
import { chapterTitles } from "./titles.ts";
import { voiceScene } from "./voice.ts";
import { splitWordsInPlace } from "../lib/split.ts";
import type { Gsap, SceneCtx, SceneField, ScrollTriggerInstance, ScrollTriggerStatic } from "./types.ts";

export interface SceneDeps {
  gsap: Gsap;
  ScrollTrigger: ScrollTriggerStatic;
  doc: Document;
  win: Window;
  field: SceneField | null;
  fixedProgress: boolean;
  syncStage?: () => void;
}

interface Conditions {
  motion?: boolean;
  reduce?: boolean;
  wide?: boolean;
}

/**
 * Registers every scene inside gsap.matchMedia. Under prefers-reduced-motion nothing is
 * created: no scrub, no pin, no hidden state, no `scenes-on` class. If any scene throws,
 * everything is reverted and the page falls back to its static, fully visible layout.
 * Returns a destroy function.
 */
export function registerScenes(deps: SceneDeps): () => void {
  const { gsap, ScrollTrigger: ST, doc, win } = deps;
  gsap.registerPlugin(ST);
  ST.config({ ignoreMobileResize: true });
  const root = doc.documentElement;
  const mm = gsap.matchMedia();
  let failed = false;

  mm.add(
    { motion: "(prefers-reduced-motion: no-preference)", reduce: "(prefers-reduced-motion: reduce)", wide: WIDE_QUERY },
    (mctx) => {
      const cond = (mctx.conditions ?? {}) as Conditions;
      const plan = planScenes({ reduced: !!cond.reduce || !cond.motion, wide: !!cond.wide });
      if (!plan.register) return undefined;

      const restores: Array<() => void> = [];
      const cleanups: Array<() => void> = [];
      const navEl = doc.querySelector<HTMLElement>(".site-header");
      const ctx: SceneCtx = {
        gsap,
        ST,
        doc,
        win,
        field: deps.field,
        plan,
        fixedProgress: deps.fixedProgress,
        syncStage: deps.syncStage,
        navHeight: navEl?.getBoundingClientRect().height || 64,
        pins: new Map<string, ScrollTriggerInstance>(),
        split(el, opts) {
          const html = el.innerHTML;
          restores.push(() => {
            el.innerHTML = html;
          });
          return splitWordsInPlace(el, opts);
        },
        token: (name) => win.getComputedStyle(root).getPropertyValue(name).trim(),
      };
      const teardown = (): void => {
        cleanups.splice(0).forEach((f) => f());
        restores.splice(0).reverse().forEach((f) => f());
        root.classList.remove("scenes-on", "pin-on");
      };

      try {
        root.classList.add("scenes-on");
        if (plan.pin) root.classList.add("pin-on");
        chapterTitles(ctx);
        heroScrollOut(ctx);
        memoryScene(ctx);
        forgottenScene(ctx);
        conversationScene(ctx);
        voiceScene(ctx);
        evidenceScene(ctx, cleanups);
        kinScene(ctx, cleanups);
        howScene(ctx);
        cleanups.push(progressDriver(ctx));
        ST.refresh();
      } catch {
        failed = true;
        teardown();
        return undefined;
      }
      return teardown;
    },
  );
  // A scene threw: undo every tween and trigger, so the static page is what the user sees.
  if (failed) mm.revert();

  return () => {
    mm.revert();
    root.classList.remove("scenes-on", "pin-on");
  };
}

