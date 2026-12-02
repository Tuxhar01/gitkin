/**
 * AudioPlayer.race.test.tsx
 *
 * Task 75: root-cause investigation of Chrome's
 *   "Failed to execute 'appendBuffer' on 'SourceBuffer': This SourceBuffer is still
 *    processing an 'appendBuffer' or 'remove' operation."
 *
 * The real AudioPlayer is rendered against an asynchronous MediaSource mock
 * (src/test/mediaSourceMock.ts). Every scenario asserts the DESIRED behaviour:
 * no InvalidStateError, no operation on a stale or detached buffer.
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
  env = installMediaSourceMock({ mode: "manual" });
});

afterEach(() => {
  env.uninstall();
});

function setup(strict = false) {
  const ref = createRef<AudioPlayerHandle>();
  const onError = vi.fn();
  const ui = <AudioPlayer ref={ref} onError={onError} />;
  const result = render(ui, strict ? { reactStrictMode: true } : undefined);
  return { ref, onError, ...result };
}

/** Run mock tasks one at a time, letting the pump's promise chain settle in between. */
async function drain() {
  await act(async () => {
    for (let i = 0; i < 200; i += 1) {
      await microtasks();
      if (!env.flush()) break;
    }
    await microtasks();
  });
}

async function settle() {
  await act(async () => {
    await microtasks();
  });
}

function throwsInLog() {
  return env.mediaLog.filter((l) => l.includes("THROWS"));
}

describe("AudioPlayer against an asynchronous SourceBuffer", () => {
  it("(a) many chunks queued before updateend are appended one at a time", async () => {
    const { ref, onError } = setup();
    const s = controlledStream();
    s.push(); s.push(); s.push(); s.push();
    s.close();
    let done = false;
    void ref.current!.play(s.stream).then(() => (done = true));
    await drain();

    const appends = env.mediaLog.filter((l) => /appendBuffer\(\d+\)$/.test(l));
    expect(appends).toHaveLength(4);
    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
    expect(env.mediaLog).toContain("ms1:endOfStream");
    expect(done).toBe(false); // playback ends on the element's `ended` event
  });

  it("(a2) each append starts only after the previous updateend", async () => {
    setup();
    const { ref } = setup();
    const s = controlledStream();
    s.push(); s.push(); s.push();
    s.close();
    void ref.current!.play(s.stream);
    await drain();
    const ops = env.mediaLog.filter((l) => /appendBuffer\(\d+\)$|updateend/.test(l));
    expect(ops).toEqual([
      "sb1:appendBuffer(4)", "sb1:updateend",
      "sb1:appendBuffer(4)", "sb1:updateend",
      "sb1:appendBuffer(4)", "sb1:updateend",
    ]);
  });

  it("(b) two play() calls in quick succession never touch the first buffer again", async () => {
    const { ref, onError } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push(); s1.push();
    void ref.current!.play(s1.stream);
    // Let session 1 open and start its first append.
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    expect(env.sourceBuffers()[0].updating).toBe(true);

    const s2 = controlledStream();
    s2.push(); s2.push();
    s2.close();
    void ref.current!.play(s2.stream);
    await drain();

    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
    // Nothing may be appended to session 1's buffer after the second play().
    const idx = env.mediaLog.indexOf("ms1:detach");
    expect(idx).toBeGreaterThan(-1);
    expect(env.mediaLog.slice(idx).some((l) => l.startsWith("sb1:appendBuffer"))).toBe(false);
    expect(env.revokeCount).toBeGreaterThanOrEqual(1);
  });

  it("(c) stop() during an update followed by a quick play() is clean", async () => {
    const { ref, onError } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push();
    void ref.current!.play(s1.stream);
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    expect(env.sourceBuffers()[0].updating).toBe(true);

    act(() => ref.current!.stop());
    const s2 = controlledStream();
    s2.push();
    s2.close();
    void ref.current!.play(s2.stream);
    await drain();

    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
  });

  it("(c2) teardown never calls endOfStream while a buffer is updating", async () => {
    const { ref } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push();
    void ref.current!.play(s1.stream);
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    act(() => ref.current!.stop());
    await drain();
    expect(env.mediaLog.filter((l) => l.includes("endOfStream THROWS"))).toEqual([]);
  });
  it("(c3) stop() during an update leaves no listeners behind on the old buffer", async () => {
    const { ref } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push();
    void ref.current!.play(s1.stream);
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    const sb = env.sourceBuffers()[0];
    act(() => ref.current!.stop());
    await drain();
    expect(sb.listenerCount("updateend")).toBe(0);
    expect(sb.listenerCount("error")).toBe(0);
  });
  it("(c4) stop() during an update lets the old pump finish and release its stream", async () => {
    const { ref } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push();
    void ref.current!.play(s1.stream);
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    act(() => ref.current!.stop());
    await drain();
    expect(s1.stream.locked).toBe(false);
  });
  it("(c5) a finished stream leaves no listeners on the SourceBuffer", async () => {
    const { ref } = setup();
    const s = controlledStream();
    s.push(); s.push(); s.push();
    s.close();
    void ref.current!.play(s.stream);
    await drain();
    const sb = env.sourceBuffers()[0];
    expect(sb.listenerCount("error")).toBe(0);
    expect(sb.listenerCount("updateend")).toBe(0);
  });

  it("(d) stream completion while the last append is updating waits for updateend", async () => {
    const { ref, onError } = setup();
    const s = controlledStream();
    s.push();
    void ref.current!.play(s.stream);
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    expect(env.sourceBuffers()[0].updating).toBe(true);
    s.close();
    await settle();
    await drain();
    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
    const log = env.mediaLog;
    expect(log.indexOf("sb1:updateend")).toBeLessThan(log.indexOf("ms1:endOfStream"));
  });

  it("(e) the element's ended event after endOfStream resolves play() and revokes the URL once", async () => {
    const { ref, onError, container } = setup();
    const s = controlledStream();
    s.push();
    s.close();
    let done = false;
    void ref.current!.play(s.stream).then(() => (done = true));
    await drain();
    const audio = container.querySelector("audio")!;
    await act(async () => {
      audio.dispatchEvent(new Event("ended"));
      await microtasks();
    });
    expect(done).toBe(true);
    expect(onError).not.toHaveBeenCalled();
    expect(env.revokeCount).toBe(1);
    expect(throwsInLog()).toEqual([]);
  });

  it("(e2) a play() right after the first chunk (audio.readyState >= 2) does not re-enter appends", async () => {
    const { ref, onError, container } = setup();
    const audio = container.querySelector("audio")!;
    Object.defineProperty(audio, "readyState", { configurable: true, value: 4 });
    const s = controlledStream();
    s.push(); s.push(); s.push();
    s.close();
    void ref.current!.play(s.stream);
    await drain();
    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
  });

  it("(f) a StrictMode double mount leaves one working player", async () => {
    const { ref, onError } = setup(true);
    const s = controlledStream();
    s.push(); s.push();
    s.close();
    void ref.current!.play(s.stream);
    await drain();
    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
    expect(env.mediaSources).toHaveLength(1);
  });

  it("(g) a stream body is read by one pump only across a replace", async () => {
    const { ref } = setup();
    const s1 = controlledStream();
    s1.push();
    void ref.current!.play(s1.stream);
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    const s2 = controlledStream();
    s2.push();
    s2.close();
    void ref.current!.play(s2.stream);
    await drain();
    // Session 1's stream must be released (cancelled), session 2's consumed.
    expect(s1.stream.locked).toBe(false);
  });

  it("(h) an error event during an append switches to the Blob fallback without further appends", async () => {
    const { ref, onError } = setup();
    const s = controlledStream();
    s.push(); s.push(); s.push();
    void ref.current!.play(s.stream).catch(() => undefined);
    await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    const sb = env.sourceBuffers()[0];
    await act(async () => { sb.injectError(); await microtasks(); });
    s.close();
    await drain();
    expect(onError).not.toHaveBeenCalled();
    expect(throwsInLog()).toEqual([]);
    const after = env.mediaLog.slice(env.mediaLog.indexOf("sb1:error"));
    expect(after.some((l) => l.startsWith("sb1:appendBuffer"))).toBe(false);
    expect(env.blobs).toHaveLength(1);
    expect(env.blobs[0].size).toBe(12);
  });
});
