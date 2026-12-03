import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createParticleField, progressFromQuery, type Loaders } from "../../src/engine/particleField.ts";
import type { ParticleRenderer, RendererFactory, RendererOptions } from "../../src/engine/types.ts";
import type { DeviceSignals } from "../../src/lib/tier.ts";

const DESKTOP: DeviceSignals = {
  hardwareConcurrency: 16,
  deviceMemory: 8,
  width: 1440,
  height: 900,
  dpr: 2,
  reducedMotion: false,
  webgl: true,
};

function fakeRenderer(kind: "webgl" | "canvas2d"): ParticleRenderer & { calls: string[] } {
  const calls: string[] = [];
  return {
    kind,
    calls,
    setProgress: (p) => void calls.push(`progress:${p}`),
    setPointer: () => void calls.push("pointer"),
    setDim: () => void calls.push("dim"),
    resize: () => void calls.push("resize"),
    renderOnce: () => void calls.push("renderOnce"),
    start: () => void calls.push("start"),
    pause: () => void calls.push("pause"),
    dispose: () => void calls.push("dispose"),
  };
}

let stage: HTMLElement;

beforeEach(() => {
  document.body.innerHTML = `<div id="stage"><canvas id="particle-canvas"></canvas><svg class="stage-fallback"></svg></div>`;
  document.documentElement.className = "";
  stage = document.getElementById("stage") as HTMLElement;
});
afterEach(() => vi.restoreAllMocks());

describe("particle field fallback chain", () => {
  it("uses WebGL when it works and starts the loop", async () => {
    const gl = fakeRenderer("webgl");
    const canvasFactory = vi.fn();
    const loaders: Loaders = { webgl: async () => () => gl, canvas2d: async () => canvasFactory as unknown as RendererFactory };
    const field = await createParticleField({ stage, signals: DESKTOP, loaders });
    expect(field.mode).toBe("webgl");
    expect(gl.calls).toContain("start");
    expect(canvasFactory).not.toHaveBeenCalled();
    expect(document.documentElement.classList.contains("engine-ready")).toBe(true);
    field.destroy();
    expect(gl.calls).toContain("dispose");
  });

  it("falls back to canvas2d when WebGL throws", async () => {
    const c2d = fakeRenderer("canvas2d");
    const seen: RendererOptions[] = [];
    const loaders: Loaders = {
      webgl: async () => () => {
        throw new Error("no webgl");
      },
      canvas2d: async () => (o) => {
        seen.push(o);
        return c2d;
      },
    };
    const field = await createParticleField({ stage, signals: DESKTOP, loaders });
    expect(field.mode).toBe("canvas2d");
    expect(c2d.calls).toContain("start");
    expect(seen[0].count).toBeLessThanOrEqual(1400);
    expect(stage.querySelectorAll("canvas").length).toBe(1);
  });

  it("falls back to canvas2d when the WebGL chunk fails to load", async () => {
    const c2d = fakeRenderer("canvas2d");
    const loaders: Loaders = {
      webgl: async () => {
        throw new Error("offline");
      },
      canvas2d: async () => () => c2d,
    };
    expect((await createParticleField({ stage, signals: DESKTOP, loaders })).mode).toBe("canvas2d");
  });

  it("falls back to the static SVG when both renderers fail", async () => {
    const boom: RendererFactory = () => {
      throw new Error("fail");
    };
    const loaders: Loaders = { webgl: async () => boom, canvas2d: async () => boom };
    const field = await createParticleField({ stage, signals: DESKTOP, loaders });
    expect(field.mode).toBe("svg");
    expect(stage.querySelector("canvas")).toBeNull();
    expect(stage.querySelectorAll("svg.stage-fallback").length).toBe(1);
    expect(stage.querySelectorAll("svg.stage-fallback circle").length).toBeGreaterThan(100);
    expect(document.documentElement.classList.contains("engine-ready")).toBe(false);
  });

  it("without WebGL goes straight to canvas2d and never loads the WebGL chunk", async () => {
    const webgl = vi.fn(async () => (() => fakeRenderer("webgl")) as RendererFactory);
    const c2d = fakeRenderer("canvas2d");
    const loaders: Loaders = { webgl, canvas2d: async () => () => c2d };
    const field = await createParticleField({ stage, signals: { ...DESKTOP, webgl: false }, loaders });
    expect(field.mode).toBe("canvas2d");
    expect(webgl).not.toHaveBeenCalled();
  });

  it("switches to canvas2d when the WebGL context is lost", async () => {
    const gl = fakeRenderer("webgl");
    const c2d = fakeRenderer("canvas2d");
    let lost: (() => void) | undefined;
    const loaders: Loaders = {
      webgl: async () => (o) => {
        lost = o.onContextLost;
        return gl;
      },
      canvas2d: async () => () => c2d,
    };
    const field = await createParticleField({ stage, signals: DESKTOP, loaders });
    lost?.();
    await vi.waitFor(() => expect(field.mode).toBe("canvas2d"));
    expect(gl.calls).toContain("dispose");
  });
});

describe("particle field setActive", () => {
  it("pauses the loop, holds state while paused, then resumes at the current progress", async () => {
    const gl = fakeRenderer("webgl");
    const loaders: Loaders = { webgl: async () => () => gl, canvas2d: async () => (() => fakeRenderer("canvas2d")) as RendererFactory };
    const field = await createParticleField({ stage, signals: DESKTOP, loaders });
    gl.calls.length = 0;

    field.setActive(false);
    expect(gl.calls).toEqual(["pause"]);
    field.setActive(false);
    field.setProgress(0.8);
    field.setDim(0.5);
    expect(gl.calls).toEqual(["pause"]); // nothing drawn or forwarded while inactive

    gl.calls.length = 0;
    field.setActive(true);
    expect(gl.calls).toEqual(["dim", "progress:0.8", "start"]);
    field.setActive(true);
    expect(gl.calls.filter((c) => c === "start").length).toBe(1);
  });

  it("leaves reduced motion alone: no loop is started on resume", async () => {
    const c2d = fakeRenderer("canvas2d");
    const loaders: Loaders = { webgl: async () => (() => fakeRenderer("webgl")) as RendererFactory, canvas2d: async () => () => c2d };
    const field = await createParticleField({ stage, signals: { ...DESKTOP, reducedMotion: true }, loaders });
    field.setActive(false);
    field.setActive(true);
    expect(c2d.calls).not.toContain("start");
    expect(c2d.calls).not.toContain("pause");
  });

});

// Feature: necrocommit, Property 55: Reduced motion disables all scrubbed motion
// Validates: Requirements 87.4, 92.5
describe("particle field with reduced motion", () => {
  it("draws a single frame and never starts a rAF loop", async () => {
    const raf = vi.spyOn(window, "requestAnimationFrame");
    const c2d = fakeRenderer("canvas2d");
    const webgl = vi.fn();
    const loaders: Loaders = { webgl: webgl as unknown as Loaders["webgl"], canvas2d: async () => () => c2d };
    const field = await createParticleField({ stage, signals: { ...DESKTOP, reducedMotion: true }, loaders });
    field.setProgress(0.6);
    expect(field.mode).toBe("static");
    expect(webgl).not.toHaveBeenCalled();
    expect(c2d.calls).toContain("renderOnce");
    expect(c2d.calls).not.toContain("start");
    expect(c2d.calls.some((c) => c.startsWith("progress:0.6"))).toBe(false);
    expect(raf).not.toHaveBeenCalled();
  });
});

describe("progressFromQuery", () => {
  it("reads ?p and ?formation", () => {
    expect(progressFromQuery("?p=0.6")).toBe(0.6);
    expect(progressFromQuery("?p=9")).toBe(1);
    expect(progressFromQuery("?formation=evidence")).toBe(0.75);
    expect(progressFromQuery("?formation=branches")).toBe(0.75);
    expect(progressFromQuery("?p=abc")).toBeNull();
    expect(progressFromQuery("")).toBeNull();
  });
});
