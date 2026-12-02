/**
 * AudioPlayer.serialized.test.tsx
 *
 * Task 76: serialized SourceBuffer operations, session safety and the Blob fallback.
 * Runs the real AudioPlayer against the asynchronous MediaSource mock.
 *
 * Validates: Requirements 66.1-66.9, 67.2
 */

import { createRef } from "react";
import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AudioPlayer, { AudioPlaybackError, type AudioPlayerHandle } from "../AudioPlayer";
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
  vi.unstubAllGlobals();
  env.uninstall();
});

function setup() {
  const ref = createRef<AudioPlayerHandle>();
  const onError = vi.fn();
  const result = render(<AudioPlayer ref={ref} onError={onError} />);
  const audio = result.container.querySelector("audio")!;
  return { ref, onError, audio, ...result };
}

async function drain() {
  await act(async () => {
    for (let i = 0; i < 300; i += 1) {
      await microtasks();
      if (!env.flush()) break;
    }
    await microtasks();
  });
}

/** Let the session open its MediaSource and start the first append. */
async function startFirstAppend() {
  await act(async () => {
    await microtasks();
    env.flush();
    await microtasks();
  });
}

function throwsInLog() {
  return env.mediaLog.filter((l) => l.includes("THROWS"));
}

function appendsOf(sb: string) {
  return env.mediaLog.filter((l) => new RegExp(`^${sb}:appendBuffer\\(\\d+\\)$`).test(l));
}

function bytesStream(chunks: number[][]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(c) {
      for (const chunk of chunks) c.enqueue(new Uint8Array(chunk));
      c.close();
    },
  });
}

function readBlob(blob: Blob): Promise<number[]> {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(Array.from(new Uint8Array(fr.result as ArrayBuffer)));
    fr.onerror = () => reject(fr.error);
    fr.readAsArrayBuffer(blob);
  });
}

async function fireEnded(audio: HTMLAudioElement) {
  await act(async () => {
    audio.dispatchEvent(new Event("ended"));
    await microtasks();
  });
}

describe("serialized operations", () => {
  it("serializes chunks that arrive before updateend, in order", async () => {
    const { ref } = setup();
    const s = controlledStream();
    void ref.current!.play(s.stream);
    await startFirstAppend();
    s.push(1); s.push(2); s.push(3);
    await act(async () => { await microtasks(); });
    s.push(4);
    s.close();
    await drain();

    const ops = env.mediaLog.filter((l) => /appendBuffer\(\d+\)$|updateend|endOfStream/.test(l));
    expect(ops).toEqual([
      "sb1:appendBuffer(1)", "sb1:updateend",
      "sb1:appendBuffer(2)", "sb1:updateend",
      "sb1:appendBuffer(3)", "sb1:updateend",
      "sb1:appendBuffer(4)", "sb1:updateend",
      "ms1:endOfStream",
    ]);
    expect(throwsInLog()).toEqual([]);
  });

  it("calls endOfStream only after the last updateend with an empty queue", async () => {
    const { ref } = setup();
    const s = controlledStream();
    s.push(); s.push(); s.push();
    s.close();
    void ref.current!.play(s.stream);
    await drain();
    const log = env.mediaLog;
    const eos = log.indexOf("ms1:endOfStream");
    expect(eos).toBeGreaterThan(-1);
    expect(log.slice(eos).some((l) => l.startsWith("sb1:appendBuffer"))).toBe(false);
    expect(log.filter((l) => l === "sb1:updateend")).toHaveLength(3);
    expect(log[eos - 1]).toBe("sb1:updateend");
    expect(throwsInLog()).toEqual([]);
  });

  it("a Chrome-like timing (updating clears before updateend) stays serialized", async () => {
    env.chromeLike = true;
    const { ref, onError, audio } = setup();
    const s = controlledStream();
    let done = false;
    void ref.current!.play(s.stream).then(() => (done = true));
    await startFirstAppend();
    for (let i = 0; i < 5; i += 1) {
      s.push(2);
      await act(async () => { await microtasks(); env.flush(); await microtasks(); });
    }
    s.close();
    await drain();
    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
    expect(appendsOf("sb1")).toHaveLength(5);
    expect(env.mediaLog).toContain("ms1:endOfStream");
    await fireEnded(audio);
    expect(done).toBe(true);
  });
});

describe("session safety", () => {
  it("Stop during an active update: no further operations, promise resolves, one revoke, no listeners", async () => {
    const { ref, onError } = setup();
    const s = controlledStream();
    s.push(); s.push(); s.push();
    let done = false;
    void ref.current!.play(s.stream).then(() => (done = true));
    await startFirstAppend();
    const sb = env.sourceBuffers()[0];
    expect(sb.updating).toBe(true);
    const logLengthBefore = env.mediaLog.length;

    act(() => ref.current!.stop());
    await drain();

    expect(done).toBe(true);
    expect(onError).not.toHaveBeenCalled();
    expect(env.revokeCount).toBe(1);
    expect(sb.listenerCount("updateend")).toBe(0);
    expect(sb.listenerCount("error")).toBe(0);
    expect(sb.listenerCount("abort")).toBe(0);
    expect(env.mediaLog.slice(logLengthBefore).filter((l) => l.startsWith("sb1:") || l.includes("endOfStream"))).toEqual([]);
    expect(throwsInLog()).toEqual([]);
    expect(s.stream.locked).toBe(false);
  });

  it("stop() twice revokes the URL once", async () => {
    const { ref } = setup();
    const s = controlledStream();
    s.push();
    void ref.current!.play(s.stream);
    await startFirstAppend();
    act(() => { ref.current!.stop(); ref.current!.stop(); });
    await drain();
    expect(env.revokeCount).toBe(1);
  });

  it("Replay after an interrupted playback plays the full new stream", async () => {
    const { ref, onError } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push();
    const p1 = ref.current!.play(s1.stream);
    await startFirstAppend();

    const p2 = ref.current!.play(bytesStream([[1, 2], [3, 4, 5], [6]]));
    await drain();
    await expect(p1).resolves.toBeUndefined();

    expect(appendsOf("sb2")).toEqual(["sb2:appendBuffer(2)", "sb2:appendBuffer(3)", "sb2:appendBuffer(1)"]);
    expect(env.mediaLog).toContain("ms2:endOfStream");
    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
    void p2;
  });

  it("two consecutive answers both play to the end", async () => {
    const { ref, audio } = setup();
    let first = false;
    let second = false;
    void ref.current!.play(bytesStream([[1], [2]])).then(() => (first = true));
    await drain();
    await fireEnded(audio);
    expect(first).toBe(true);

    void ref.current!.play(bytesStream([[3], [4], [5]])).then(() => (second = true));
    await drain();
    expect(second).toBe(false);
    await fireEnded(audio);
    expect(second).toBe(true);

    expect(env.mediaLog).toContain("ms1:endOfStream");
    expect(env.mediaLog).toContain("ms2:endOfStream");
    expect(env.revokeCount).toBe(2);
    expect(throwsInLog()).toEqual([]);
  });

  it("ignores stale updateend, sourceopen and ended events from a previous session", async () => {
    const { ref, audio } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push();
    void ref.current!.play(s1.stream);
    await startFirstAppend();
    const ms1 = env.mediaSources[0];
    const sb1 = env.sourceBuffers()[0];

    const s2 = controlledStream();
    s2.push();
    let done2 = false;
    void ref.current!.play(s2.stream).then(() => (done2 = true));
    await startFirstAppend();
    const before = env.mediaLog.length;

    await act(async () => {
      (sb1 as unknown as { emit(t: string): void }).emit("updateend");
      (ms1 as unknown as { emit(t: string): void }).emit("sourceopen");
      audio.dispatchEvent(new Event("ended")); // session 2 has not finished yet
      await microtasks();
    });

    const added = env.mediaLog.slice(before);
    expect(added.some((l) => l.startsWith("sb1:") || l.startsWith("ms1:"))).toBe(false);
    expect(done2).toBe(false);
    expect(throwsInLog()).toEqual([]);
  });

  it("unmount mid-stream cleans everything up", async () => {
    const { ref, unmount } = setup();
    const s = controlledStream();
    s.push(); s.push();
    let done = false;
    void ref.current!.play(s.stream).then(() => (done = true));
    await startFirstAppend();
    const sb = env.sourceBuffers()[0];
    unmount();
    await drain();
    expect(done).toBe(true);
    expect(env.revokeCount).toBe(1);
    expect(sb.listenerCount("updateend")).toBe(0);
    expect(s.stream.locked).toBe(false);
    expect(throwsInLog()).toEqual([]);
  });

  it("an asynchronous detach after stop() and a quick new play() stays clean", async () => {
    env.asyncDetach = true;
    const { ref, onError } = setup();
    const s1 = controlledStream();
    s1.push(); s1.push();
    void ref.current!.play(s1.stream);
    await startFirstAppend();
    void ref.current!.play(bytesStream([[1], [2]]));
    await drain();
    expect(throwsInLog()).toEqual([]);
    expect(onError).not.toHaveBeenCalled();
    expect(appendsOf("sb2")).toHaveLength(2);
  });
});

describe("Blob fallback", () => {
  it("plays the complete audio from a Blob when MediaSource is unsupported", async () => {
    vi.stubGlobal("MediaSource", undefined);
    const { ref, onError, audio } = setup();
    let done = false;
    void ref.current!.play(bytesStream([[1, 2], [3]])).then(() => (done = true));
    await drain();

    expect(env.mediaSources).toHaveLength(0);
    expect(env.blobs).toHaveLength(1);
    expect(env.blobs[0].type).toBe("audio/mpeg");
    expect(await readBlob(env.blobs[0])).toEqual([1, 2, 3]);
    expect(env.audioCalls).toContain("play");
    expect(done).toBe(false);
    await fireEnded(audio);
    expect(done).toBe(true);
    expect(env.revokeCount).toBe(1);
    expect(onError).not.toHaveBeenCalled();
  });

  it("falls back to a Blob when addSourceBuffer throws", async () => {
    env.addSourceBufferThrows = true;
    const { ref, onError, audio } = setup();
    let done = false;
    void ref.current!.play(bytesStream([[7], [8, 9]])).then(() => (done = true));
    await drain();
    expect(await readBlob(env.blobs[0])).toEqual([7, 8, 9]);
    await fireEnded(audio);
    expect(done).toBe(true);
    // One URL for the MediaSource, one for the Blob, each revoked once.
    expect(env.created).toHaveLength(2);
    expect(env.revokeCount).toBe(2);
    expect(new Set(env.revoked).size).toBe(2);
    expect(onError).not.toHaveBeenCalled();
  });

  for (const failAt of [1, 2, 3, 4]) {
    for (const chromeLike of [false, true]) {
      it(`falls back with all chunks in order when append #${failAt} throws InvalidStateError (chromeLike=${chromeLike})`, async () => {
        env.chromeLike = chromeLike;
        env.failAppendAt = failAt;
        const { ref, onError, audio } = setup();
        const chunks = [[1, 2], [3], [4, 5, 6], [7, 8]];
        let done = false;
        void ref.current!.play(bytesStream(chunks)).then(() => (done = true));
        await drain();

        expect(env.blobs).toHaveLength(1);
        const all = chunks.flat();
        expect(env.blobs[0].size).toBe(all.length);
        expect(await readBlob(env.blobs[0])).toEqual(all);
        expect(onError).not.toHaveBeenCalled();
        // The mock only logs injected throws; nothing else may throw.
        expect(throwsInLog().filter((l) => !l.includes("injected"))).toEqual([]);
        await fireEnded(audio);
        expect(done).toBe(true);
        expect(env.revokeCount).toBe(2);
      });
    }
  }

  it("a SourceBuffer error event mid-stream falls back to a Blob with every chunk", async () => {
    const { ref, onError, audio } = setup();
    const s = controlledStream();
    s.push(2); s.push(3);
    let done = false;
    void ref.current!.play(s.stream).then(() => (done = true));
    await startFirstAppend();
    await act(async () => { env.sourceBuffers()[0].injectError(); await microtasks(); });
    s.push(4);
    s.close();
    await drain();
    expect(env.blobs[0].size).toBe(9);
    expect(onError).not.toHaveBeenCalled();
    await fireEnded(audio);
    expect(done).toBe(true);
  });

  it("rejects with an AudioPlaybackError when Blob playback is refused", async () => {
    vi.stubGlobal("MediaSource", undefined);
    env.playRejectsWith = new DOMException("raw browser detail", "NotAllowedError");
    const { ref, onError } = setup();
    const promise = ref.current!.play(bytesStream([[1], [2]]));
    const caught = promise.catch((e: unknown) => e);
    await drain();
    const err = await caught;

    expect(err).toBeInstanceOf(AudioPlaybackError);
    const typed = err as AudioPlaybackError;
    expect(typed.message).not.toMatch(/raw browser detail|NotAllowed/);
    expect((typed.cause as DOMException).name).toBe("NotAllowedError");
    expect(onError).toHaveBeenCalledTimes(1);
    expect(env.revokeCount).toBe(1);
  });

  it("rejects with an AudioPlaybackError when the stream itself fails", async () => {
    const { ref } = setup();
    const s = controlledStream();
    const caught = ref.current!.play(s.stream).catch((e: unknown) => e);
    await startFirstAppend();
    s.error(new Error("network down"));
    await drain();
    expect(await caught).toBeInstanceOf(AudioPlaybackError);
    expect(env.revokeCount).toBe(1);
  });
});
