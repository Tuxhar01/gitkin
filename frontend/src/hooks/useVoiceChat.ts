/**
 * useVoiceChat.ts
 *
 * Orchestrates the voice round-trip and keeps the conversation history:
 *
 *   1. MicRecorder delivers a WebM Blob -> onBlobReady(blob)
 *   2. POST /api/audio/transcribe; status -> "processing"
 *   3. The response body (audio/mpeg) is split with tee():
 *        - one branch streams straight into AudioPlayer for immediate playback
 *        - the other is collected into a Blob so the turn can be replayed
 *   4. X-Transcript / X-Answer / X-Citations headers become a new history turn.
 *      A turn is appended on every successful round-trip, even when its text
 *      repeats or is empty.
 *
 * Requirements: 2.1, 2.3, 3.3, 4.1
 */

import { useCallback, useRef, useState } from "react";
import type { AudioPlayerHandle } from "../components/AudioPlayer";
import { ApiError, askByVoice, type CitedCommit, type TimelineEntry } from "../api/client";

// ---------------------------------------------------------------------------
// Public interface
// ---------------------------------------------------------------------------

/** One question-and-answer exchange with the ghost. */
export interface VoiceTurn {
  id: number;
  /** The transcribed question (empty string when the server sent none). */
  userText: string;
  /** The ghost's written answer, with [SHA:...] markers. */
  ghostText: string;
  /** Validated commits cited in the answer. */
  citations: CitedCommit[];
  /** Server's evidence status for this answer (X-Answer-Status). */
  status: string | null;
  /** Cited commits in chronological order, with stage and evidence basis. */
  timeline: TimelineEntry[];
  /** Full answer audio for replay; null until the stream has been fully received. */
  audio: Blob | null;
}

export interface VoiceChatState {
  /** Current pipeline state. */
  status: "idle" | "recording" | "processing" | "error";
  /** Human-readable error detail, or null when there is no error. */
  errorMessage: string | null;
  /** The most recent transcribed question, or null before the first turn. */
  transcript: string | null;
  /** The most recent ghost answer, or null before the first turn. */
  ghostText: string | null;
  /** Every completed turn, oldest first. */
  turns: VoiceTurn[];
  /** Begin microphone capture. No-op when status is not "idle". */
  startRecording: () => void;
  /** Stop recording, or cancel an in-flight request while processing. */
  stopRecording: () => void;
  /** Called with MicRecorder's Blob; runs the voice round-trip. */
  onBlobReady: (blob: Blob) => void;
  /** Play a previous turn's answer again. No-op until its audio is captured. */
  replay: (turnId: number) => void;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

/**
 * @param audioPlayerRef  Ref to the AudioPlayer used for live playback and replay.
 */
export function useVoiceChat(
  audioPlayerRef?: React.RefObject<AudioPlayerHandle | null>,
  repoId?: string | null,
): VoiceChatState {
  const [status, setStatus] = useState<VoiceChatState["status"]>("idle");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [turns, setTurns] = useState<VoiceTurn[]>([]);

  /** AbortController for the in-flight request, so stopRecording() can cancel it. */
  const abortCtrlRef = useRef<AbortController | null>(null);
  /** Monotonic turn id; stable React keys even when two turns have identical text. */
  const nextIdRef = useRef(1);
  /** Latest repository id, read when a recording is sent. */
  const repoIdRef = useRef<string | null | undefined>(repoId);
  repoIdRef.current = repoId;

  const setError = useCallback((message: string) => {
    setStatus("error");
    setErrorMessage(message);
  }, []);

  // -------------------------------------------------------------------------
  // Voice round-trip
  // -------------------------------------------------------------------------

  const runPipeline = useCallback(
    async (blob: Blob) => {
      setStatus("processing");
      setErrorMessage(null);

      abortCtrlRef.current?.abort();
      const ctrl = new AbortController();
      abortCtrlRef.current = ctrl;

      let result;
      try {
        result = await askByVoice(blob, ctrl.signal, repoIdRef.current);
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          setStatus("idle");
          return;
        }
        if (err instanceof ApiError || err instanceof Error) {
          setError(err.message);
        } else {
          setError("Network error.");
        }
        return;
      }

      const id = nextIdRef.current++;
      setTurns((prev) => [
        ...prev,
        {
          id,
          userText: result.transcript ?? "",
          ghostText: result.answer ?? "",
          citations: result.citations,
          status: result.status,
          timeline: result.timeline,
          audio: null,
        },
      ]);

      // Split the stream: play one branch now, keep the other for replay.
      const [playBranch, saveBranch] = result.audio.tee();
      audioPlayerRef?.current?.play(playBranch);

      new Response(saveBranch)
        .arrayBuffer()
        .then((buffer) => {
          const audio = new Blob([buffer], { type: "audio/mpeg" });
          setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, audio } : t)));
        })
        .catch(() => {
          // Replay is a convenience; live playback already has its own error path.
        });

      setStatus("idle");
    },
    [audioPlayerRef, setError],
  );

  // -------------------------------------------------------------------------
  // Controls
  // -------------------------------------------------------------------------

  const startRecording = useCallback(() => {
    if (status !== "idle" && status !== "error") return;
    setErrorMessage(null);
    setStatus("recording");
  }, [status]);

  const stopRecording = useCallback(() => {
    if (status === "processing") {
      abortCtrlRef.current?.abort();
      setStatus("idle");
    }
  }, [status]);

  const onBlobReady = useCallback(
    (blob: Blob) => {
      void runPipeline(blob);
    },
    [runPipeline],
  );

  const replay = useCallback(
    (turnId: number) => {
      const turn = turns.find((t) => t.id === turnId);
      if (!turn?.audio) return;
      audioPlayerRef?.current?.play(turn.audio.stream() as ReadableStream<Uint8Array>);
    },
    [turns, audioPlayerRef],
  );

  const last = turns.length > 0 ? turns[turns.length - 1] : null;

  return {
    status,
    errorMessage,
    transcript: last ? last.userText : null,
    ghostText: last ? last.ghostText : null,
    turns,
    startRecording,
    stopRecording,
    onBlobReady,
    replay,
  };
}