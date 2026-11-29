import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AudioPlayerHandle } from "../components/AudioPlayer";
import { ApiError, askText, speak, transcribeOnly } from "../api/client";
import type { RAGAnswer } from "../api/client";
import { makeAnswer } from "../test/fixtures";
import { useVoiceChat } from "./useVoiceChat";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, askText: vi.fn(), speak: vi.fn(), transcribeOnly: vi.fn() };
});

const askTextMock = vi.mocked(askText);
const speakMock = vi.mocked(speak);
const transcribeMock = vi.mocked(transcribeOnly);

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

function makePlayer() {
  const player = {
    play: vi.fn<AudioPlayerHandle["play"]>(async () => undefined),
    stop: vi.fn<AudioPlayerHandle["stop"]>(),
  };
  return { player, ref: { current: player } };
}

function setup(initialRepo: string | null = "r1") {
  const { player, ref } = makePlayer();
  const view = renderHook(({ repoId }) => useVoiceChat(ref, repoId), {
    initialProps: { repoId: initialRepo as string | null },
  });
  return { player, ...view };
}

beforeEach(() => {
  askTextMock.mockReset();
  speakMock.mockReset();
  transcribeMock.mockReset();
  speakMock.mockImplementation(async () => new Response("audio"));
});

describe("useVoiceChat", () => {
  it("typed turn: calls askText with repoId, speaks, plays and ends idle", async () => {
    askTextMock.mockResolvedValue(makeAnswer());
    const { result, player } = setup("r1");
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.turns).toHaveLength(1));
    await waitFor(() => expect(result.current.status).toBe("idle"));

    expect(askTextMock).toHaveBeenCalledWith("r1", "why?", expect.any(AbortSignal));
    // [SHA:...] markers are not sent to speech synthesis.
    expect(speakMock.mock.calls[0][0]).toBe("I added the lock.");
    expect(player.play).toHaveBeenCalledTimes(1);
    expect(result.current.turns[0].audioState).toBe("ready");
    expect(result.current.ghostText).toContain("I added the lock.");
    expect(result.current.notice).toBeNull();
  });

  it("stop() mid-request aborts the signal and nothing mutates state afterwards", async () => {
    const d = deferred<RAGAnswer>();
    askTextMock.mockReturnValue(d.promise);
    const { result } = setup();
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.status).toBe("investigating"));
    const signal = askTextMock.mock.calls[0][2] as AbortSignal;
    expect(signal.aborted).toBe(false);

    act(() => result.current.stop());
    expect(signal.aborted).toBe(true);
    expect(result.current.status).toBe("idle");

    // The response arrives anyway; it must be discarded.
    await act(async () => d.resolve(makeAnswer()));
    await flush();
    expect(result.current.turns).toHaveLength(0);
    expect(result.current.ghostText).toBeNull();
    expect(result.current.status).toBe("idle");
    expect(speakMock).not.toHaveBeenCalled();
  });

  it("stop() mid-request does not turn a late rejection into an error", async () => {
    const d = deferred<RAGAnswer>();
    askTextMock.mockReturnValue(d.promise);
    const { result } = setup();
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.status).toBe("investigating"));
    act(() => result.current.stop());
    await act(async () => d.reject(new ApiError(500, "boom")));
    await flush();
    expect(result.current.status).toBe("idle");
    expect(result.current.errorMessage).toBeNull();
  });

  it("stop() while audio is playing stops the player and ignores its completion", async () => {
    askTextMock.mockResolvedValue(makeAnswer());
    const playing = deferred<void>();
    const { result, player } = setup();
    player.play.mockReturnValue(playing.promise);
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.status).toBe("speaking"));
    await waitFor(() => expect(player.play).toHaveBeenCalled());

    act(() => result.current.stop());
    expect(player.stop).toHaveBeenCalled();
    expect(result.current.status).toBe("idle");

    await act(async () => playing.resolve());
    await flush();
    expect(result.current.status).toBe("idle");
    expect(result.current.turns[0].audioState).toBe("pending"); // not marked ready after a stop
  });

  it("a stale response after a generation bump does not update ghostText", async () => {
    const first = deferred<RAGAnswer>();
    const second = deferred<RAGAnswer>();
    askTextMock.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const { result } = setup();

    act(() => result.current.askTyped("first"));
    await waitFor(() => expect(askTextMock).toHaveBeenCalledTimes(1));
    act(() => result.current.askTyped("second")); // bumps the generation, aborts the first
    await waitFor(() => expect(askTextMock).toHaveBeenCalledTimes(2));
    expect((askTextMock.mock.calls[0][2] as AbortSignal).aborted).toBe(true);

    await act(async () => second.resolve(makeAnswer({ text: "SECOND ANSWER", turn_id: "t2" })));
    await waitFor(() => expect(result.current.ghostText).toBe("SECOND ANSWER"));
    await act(async () => first.resolve(makeAnswer({ text: "STALE ANSWER", turn_id: "t1" })));
    await flush();

    expect(result.current.ghostText).toBe("SECOND ANSWER");
    expect(result.current.turns.map((t) => t.turnId)).toEqual(["t2"]);
  });

  it("changing repoId aborts the in-flight request and returns to idle", async () => {
    const d = deferred<RAGAnswer>();
    askTextMock.mockReturnValue(d.promise);
    const { result, rerender } = setup("r1");
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.status).toBe("investigating"));
    const signal = askTextMock.mock.calls[0][2] as AbortSignal;

    rerender({ repoId: "r2" });
    expect(signal.aborted).toBe(true);
    await waitFor(() => expect(result.current.status).toBe("idle"));

    await act(async () => d.resolve(makeAnswer()));
    await flush();
    expect(result.current.turns).toHaveLength(0);
  });

  it("a rejected speak() keeps the answer, ends idle with a notice, and does not throw", async () => {
    askTextMock.mockResolvedValue(makeAnswer());
    speakMock.mockRejectedValue(new ApiError(502, "Speech synthesis service unavailable"));
    const { result } = setup();
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.notice).not.toBeNull());

    expect(result.current.status).toBe("idle");
    expect(result.current.errorMessage).toBeNull();
    expect(result.current.ghostText).toContain("I added the lock.");
    expect(result.current.turns[0].audioState).toBe("none");
  });

  it("a rejected play() keeps the answer, ends idle with a notice, and does not throw", async () => {
    askTextMock.mockResolvedValue(makeAnswer());
    const { result, player } = setup();
    player.play.mockRejectedValue(new Error("NotAllowedError"));
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.notice).not.toBeNull());

    expect(result.current.status).toBe("idle");
    expect(result.current.errorMessage).toBeNull();
    expect(result.current.ghostText).toContain("I added the lock.");
    expect(result.current.turns[0].audioState).toBe("none");
  });

  it("replay calls only speak, not transcribe or answer", async () => {
    askTextMock.mockResolvedValue(makeAnswer());
    const { result, player } = setup();
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.turns[0]?.audioState).toBe("ready"));

    askTextMock.mockClear();
    speakMock.mockClear();
    player.play.mockClear();
    act(() => result.current.replay("turn-1"));
    await waitFor(() => expect(player.play).toHaveBeenCalledTimes(1));

    expect(speakMock).toHaveBeenCalledTimes(1);
    expect(speakMock.mock.calls[0][0]).toBe("I added the lock.");
    expect(askTextMock).not.toHaveBeenCalled();
    expect(transcribeMock).not.toHaveBeenCalled();
    expect(result.current.turns).toHaveLength(1);
  });

  it("starting a new turn stops the previous playback before the new one plays", async () => {
    askTextMock
      .mockResolvedValueOnce(makeAnswer({ turn_id: "t1" }))
      .mockResolvedValueOnce(makeAnswer({ turn_id: "t2", text: "Second." }));
    const { result, player } = setup();
    const neverEnds = deferred<void>();
    player.play.mockReturnValueOnce(neverEnds.promise);

    act(() => result.current.askTyped("one"));
    await waitFor(() => expect(player.play).toHaveBeenCalledTimes(1));
    player.stop.mockClear(); // beginTurn also calls stop() defensively for the first turn

    act(() => result.current.askTyped("two"));
    expect(player.stop).toHaveBeenCalled(); // previous audio stopped immediately
    await waitFor(() => expect(player.play).toHaveBeenCalledTimes(2));

    const stopOrder = Math.min(...player.stop.mock.invocationCallOrder);
    const secondPlayOrder = player.play.mock.invocationCallOrder[1];
    expect(stopOrder).toBeLessThan(secondPlayOrder);

    // The first turn finishing late must not touch the second turn's state.
    await act(async () => neverEnds.resolve());
    await waitFor(() => expect(result.current.status).toBe("idle"));
    expect(result.current.turns.map((t) => [t.turnId, t.audioState])).toEqual([
      ["t1", "pending"],
      ["t2", "ready"],
    ]);
  });

  it("voice turn: transcribes, then answers the transcript", async () => {
    transcribeMock.mockResolvedValue({ question: "  spoken question " });
    askTextMock.mockResolvedValue(makeAnswer());
    const { result } = setup();
    act(() => result.current.onBlobReady(new Blob(["x"])));
    await waitFor(() => expect(result.current.turns).toHaveLength(1));
    expect(askTextMock.mock.calls[0][1]).toBe("spoken question");
    expect(result.current.transcript).toBe("spoken question");
  });

  it("surfaces an answer failure as an error status", async () => {
    askTextMock.mockRejectedValue(new ApiError(503, "The language model is unavailable right now. Try again shortly."));
    const { result } = setup();
    act(() => result.current.askTyped("why?"));
    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.errorMessage).toContain("unavailable");
  });
});
