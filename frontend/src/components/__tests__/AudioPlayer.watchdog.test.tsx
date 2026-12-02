/**
 * AudioPlayer.watchdog.test.tsx
 *
 * Task 77: the bounded stall watchdog is a safety net that selects the Blob fallback.
 *
 * Validates: Requirements 66.2, 66.3, 67.2
 */

import { createRef } from "react";
import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AudioPlayer, { type AudioPlayerHandle } from "../AudioPlayer";
import {
  controlledStream,
  installMediaSourceMock,
  microtasks,
  type MediaSourceMockEnv,
} from "../../test/mediaSourceMock";

let env: MediaSourceMockEnv;

beforeEach(() => {
  vi.useFakeTimers();
  env = installMediaSourceMock({ mode: "manual" });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  env.uninstall();
});

function setup() {
  const ref = createRef<AudioPlayerHandle>();
  render(<AudioPlayer ref={ref} />);
  return ref;
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
    await microtasks();
  });
}

describe("stall watchdog", () => {
  it("falls back to a Blob when sourceopen never fires", async () => {
    const ref = setup();
    const s = controlledStream();
    void ref.current!.play(s.stream);
    await act(async () => { await microtasks(); });
    s.push(3);
    s.close();
    await advance(2900);
    expect(env.blobs).toHaveLength(0);
    await advance(200);
    expect(env.blobs).toHaveLength(1);
    expect(env.audioCalls).toContain("play");
  });

  it("falls back to a Blob when an append never fires updateend", async () => {
    const ref = setup();
    const s = controlledStream();
    void ref.current!.play(s.stream);
    await act(async () => {
      await microtasks();
      env.flush(); // sourceopen
      await microtasks();
    });
    s.push(3);
    s.close();
    await act(async () => { await microtasks(); }); // append starts, updateend never runs
    expect(env.appendCalls).toBe(1);
    await advance(4900);
    expect(env.blobs).toHaveLength(0);
    await advance(200);
    expect(env.blobs).toHaveLength(1);
  });

  it("clears the timer on stop so no late fallback happens", async () => {
    const ref = setup();
    const s = controlledStream();
    void ref.current!.play(s.stream);
    await act(async () => { await microtasks(); });
    s.push(3);
    s.close();
    await act(async () => { ref.current!.stop(); await microtasks(); });
    expect(vi.getTimerCount()).toBe(0);
    await advance(10_000);
    expect(env.blobs).toHaveLength(0);
  });
});
