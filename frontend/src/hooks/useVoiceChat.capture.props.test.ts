import { act, renderHook } from "@testing-library/react";
import fc from "fast-check";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AudioPlayerHandle } from "../components/AudioPlayer";
import { askText, speak, transcribeOnly } from "../api/client";
import type { RAGAnswer } from "../api/client";
import { makeAnswer } from "../test/fixtures";
import { useVoiceChat, type TurnOrigin, type VoiceTurn } from "./useVoiceChat";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, askText: vi.fn(), speak: vi.fn(), transcribeOnly: vi.fn() };
});

const askTextMock = vi.mocked(askText);
const speakMock = vi.mocked(speak);

const flush = () =>
  act(async () => {
    await new Promise((r) => setTimeout(r, 0));
  });

type Cmd =
  | { kind: "ask" }
  | { kind: "switch"; to: number; stops: boolean }
  | { kind: "resolve"; pick: number };

const cmdArb: fc.Arbitrary<Cmd> = fc.oneof(
  fc.constant<Cmd>({ kind: "ask" }),
  fc.record<Cmd>({ kind: fc.constant("switch"), to: fc.integer({ min: 0, max: 3 }), stops: fc.boolean() }),
  fc.record<Cmd>({ kind: fc.constant("resolve"), pick: fc.nat({ max: 5 }) }),
);

// Feature: necrocommit, Property 47: Active-turn capture survives a conversation switch
describe("Property 47: active-turn capture survives a conversation switch", () => {
  beforeEach(() => {
    askTextMock.mockReset();
    speakMock.mockReset();
    speakMock.mockImplementation(async () => new Response("audio"));
    vi.mocked(transcribeOnly).mockReset();
  });

  /** **Validates: Requirements 78.23, 78.24** */
  it("a turn is reported only for the conversation it started in, and never after a stop", async () => {
    await fc.assert(
      fc.asyncProperty(fc.array(cmdArb, { minLength: 1, maxLength: 14 }), async (cmds) => {
        const player = { play: vi.fn<AudioPlayerHandle["play"]>(async () => undefined), stop: vi.fn() };
        const playerRef = { current: player };
        const completions: { turn: VoiceTurn; origin: TurnOrigin }[] = [];
        const onTurnComplete = (turn: VoiceTurn, origin: TurnOrigin) => completions.push({ turn, origin });

        // Each ask gets a deferred answer the model resolves later (possibly never, possibly late).
        const pending = new Map<string, (a: RAGAnswer) => void>();
        askTextMock.mockImplementation(
          (_repo, question) =>
            new Promise<RAGAnswer>((resolve) => {
              pending.set(question, resolve);
            }),
        );

        const view = renderHook(
          ({ conv }: { conv: string }) =>
            useVoiceChat(playerRef, "r1", { conversationId: conv, onTurnComplete }),
          { initialProps: { conv: "c0" } },
        );

        let current = "c0";
        let asked = 0;
        let live: string | null = null; // the one question that may still complete
        const startedIn = new Map<string, string>();
        const order: string[] = [];
        let expected = 0;

        for (const cmd of cmds) {
          if (cmd.kind === "ask") {
            const q = `q${asked++}`;
            startedIn.set(q, current);
            order.push(q);
            live = q;
            act(() => view.result.current.askTyped(q));
          } else if (cmd.kind === "switch") {
            current = `c${cmd.to}`;
            if (cmd.stops) {
              live = null;
              act(() => view.result.current.stop());
            }
            view.rerender({ conv: current });
          } else {
            const open = order.filter((q) => pending.has(q));
            if (open.length === 0) continue;
            const q = open[cmd.pick % open.length];
            const resolve = pending.get(q)!;
            pending.delete(q);
            if (q === live) expected += 1;
            await act(async () => resolve(makeAnswer({ turn_id: q })));
            await flush();
          }
          // Invariant after every step.
          expect(completions.length).toBe(expected);
          for (const c of completions) {
            expect(c.origin.conversationId).toBe(startedIn.get(c.turn.turnId));
          }
        }
        view.unmount();
      }),
      { numRuns: 100 },
    );
  });

  it("example: a late answer after a switch is dropped, not saved to the new conversation", async () => {
    const player = { play: vi.fn<AudioPlayerHandle["play"]>(async () => undefined), stop: vi.fn() };
        const playerRef = { current: player };
    const done: TurnOrigin[] = [];
    let release!: (a: RAGAnswer) => void;
    askTextMock.mockImplementation(() => new Promise<RAGAnswer>((r) => (release = r)));
    const view = renderHook(
      ({ conv }: { conv: string }) =>
        useVoiceChat(playerRef, "r1", { conversationId: conv, onTurnComplete: (_t, o) => done.push(o) }),
      { initialProps: { conv: "a" } },
    );
    act(() => view.result.current.askTyped("why?"));
    act(() => view.result.current.stop());
    view.rerender({ conv: "b" });
    await act(async () => release(makeAnswer()));
    await flush();
    expect(done).toEqual([]);
    expect(view.result.current.turns).toEqual([]);
  });
});
