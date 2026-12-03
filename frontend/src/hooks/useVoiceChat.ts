/**
 * useVoiceChat.ts
 *
 * State machine for one conversation with the ghost.
 *
 *   voice:  MicRecorder blob -> transcribeOnly -> askText -> speak -> play
 *   typed:  askTyped(question) ->                 askText -> speak -> play
 *   replay: replay(turnId | text) ->                         speak -> play
 *
 * Statuses: idle | listening | transcribing | investigating | speaking | error.
 *
 * Races are handled with a generation counter. Every turn captures the value
 * of `generationRef` when it starts; Stop, a new turn and a repository change
 * all increment it. Any async result whose captured generation no longer
 * matches is discarded, so a late response can never touch state. Each turn
 * also owns one AbortController, aborted on the same three events.
 *
 * Requirements: 11.1, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { AudioPlayerHandle } from "../components/AudioPlayer";
import {
  ApiError,
  askText,
  speak,
  transcribeOnly,
  type CitedCommit,
  type RAGAnswer,
  type TimelineEntry,
} from "../api/client";

// ---------------------------------------------------------------------------
// Public interface
// ---------------------------------------------------------------------------

export type VoiceStatus =
  | "idle"
  | "listening"
  | "transcribing"
  | "investigating"
  | "speaking"
  | "error";

/** Audio availability of a turn. "none" means the answer is shown as text only. */
export type TurnAudioState = "pending" | "ready" | "none";

/** One question-and-answer exchange with the ghost. */
export interface VoiceTurn {
  /** Same as `turnId`; stable React key. */
  id: string;
  /** Backend turn id; pass to `getTurn` / `getCommit`. */
  turnId: string;
  /** Repository the question was asked against (null when the server chose). */
  repoId: string | null;
  /** The question (transcribed or typed). */
  userText: string;
  /** The ghost's written answer, with [SHA:...] markers. */
  ghostText: string;
  /** Validated commits cited in the answer. */
  citations: CitedCommit[];
  /** answered | partial | unknown | not_ingested */
  status: string;
  /** Cited commits in chronological order, with stage and evidence basis. */
  timeline: TimelineEntry[];
  /** Note about timeline ordering (order is not causation); may be empty. */
  timelineNote: string;
  /** Things the history does not establish. */
  unknowns: string[];
  /** pending until speech has played, none when audio failed. */
  audioState: TurnAudioState;
}

export interface VoiceChatState {
  status: VoiceStatus;
  /** Human-readable error detail, or null when there is no error. */
  errorMessage: string | null;
  /** HTTP status behind errorMessage (ApiError only), else null. */
  errorStatus: number | null;
  /** Retry-After seconds behind errorMessage, when the server sent one. */
  errorRetryAfterS: number | null;
  /** Gentle, non-error message, e.g. "audio unavailable, showing text only". */
  notice: string | null;
  /** The most recent question, or null before the first turn. */
  transcript: string | null;
  /** The most recent ghost answer, or null before the first turn. */
  ghostText: string | null;
  /** Every completed turn, oldest first. */
  turns: VoiceTurn[];
  /** Begin microphone capture state. No-op unless idle or error. */
  startRecording: () => void;
  /** Leave the listening state, or stop whatever is in flight. */
  stopRecording: () => void;
  /** Called with MicRecorder's Blob; runs the full voice turn. */
  onBlobReady: (blob: Blob) => void;
  /** Ask a typed question; skips speech-to-text. */
  askTyped: (question: string) => void;
  /** Abort the in-flight turn and stop any audio. */
  stop: () => void;
  /** Speak a prior answer again (by turn id) or arbitrary text. Calls only `speak`. */
  replay: (turnIdOrText: string) => void;
  /**
   * Replace the conversation with restored turns (e.g. from storage).
   * Cancels anything in flight and never plays audio.
   */
  hydrate: (restored: VoiceTurn[]) => void;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const SHA_MARKER_RE = /\[SHA:[0-9a-f]{40}\]/g;
/** Server limit for POST /tts/stream. */
const MAX_SPEECH_CHARS = 6000;
const NO_AUDIO_NOTICE = "Kin's voice failed, so the answer is shown as text only.";

function isAbort(err: unknown): boolean {
  return err instanceof Error && err.name === "AbortError";
}

/** Text to speak: the answer without raw [SHA:...] markers, within the server limit. */
function speechText(text: string): string {
  return text.replace(SHA_MARKER_RE, "").replace(/[ \t]{2,}/g, " ").trim().slice(0, MAX_SPEECH_CHARS);
}

function toTurn(answer: RAGAnswer, userText: string, repoId: string | null): VoiceTurn {
  const timelineBySha = new Map(answer.timeline.map((t) => [t.sha, t]));
  const citations: CitedCommit[] = answer.cited_shas.map((sha) => {
    const entry = timelineBySha.get(sha);
    return {
      sha,
      short_sha: sha.slice(0, 7),
      message: answer.evidence[sha]?.message ?? entry?.subject,
      author: entry?.author,
      timestamp: entry?.timestamp,
    };
  });
  return {
    id: answer.turn_id,
    turnId: answer.turn_id,
    repoId: answer.repo_id ?? repoId,
    userText,
    ghostText: answer.text,
    citations,
    status: answer.status,
    timeline: answer.timeline,
    timelineNote: answer.timeline_note,
    unknowns: answer.unknowns,
    audioState: "pending",
  };
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

/** Where a turn started. Captured when the turn begins and handed to `onTurnComplete`. */
export interface TurnOrigin {
  conversationId: string | null;
  repoId: string | null;
}

export interface VoiceChatOptions {
  /** Conversation the next turn belongs to. Read when a turn starts, not when it ends. */
  conversationId?: string | null;
  /**
   * Called once when a turn finishes with a final answer, before speech starts.
   * Never called for a cancelled, stale or failed turn, so partial turns are never reported.
   */
  onTurnComplete?: (turn: VoiceTurn, origin: TurnOrigin) => void;
  /**
   * Speak a finished answer automatically (default true). When false, no speech request is made
   * after an answer and the status goes straight to idle. Read when the answer arrives.
   * Manual replay is unaffected.
   */
  autoSpeak?: boolean;
}

/**
 * @param audioPlayerRef  Ref to the AudioPlayer used for playback.
 * @param repoId          Active repository; changing it cancels the in-flight turn.
 * @param options         Conversation id and completion callback (see VoiceChatOptions).
 */
export function useVoiceChat(
  audioPlayerRef?: React.RefObject<AudioPlayerHandle | null>,
  repoId?: string | null,
  options?: VoiceChatOptions,
): VoiceChatState {
  const [status, setStatus] = useState<VoiceStatus>("idle");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  // HTTP status and Retry-After of the error above (only meaningful while errorMessage is set).
  const [errorInfo, setErrorInfo] = useState<{ status: number; retryAfterS: number | null } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [turns, setTurns] = useState<VoiceTurn[]>([]);

  const generationRef = useRef(0);
  const abortCtrlRef = useRef<AbortController | null>(null);
  /** Generation that currently owns audio playback, or null. */
  const playbackLockRef = useRef<number | null>(null);
  const turnsRef = useRef<VoiceTurn[]>([]);
  turnsRef.current = turns;
  const repoIdRef = useRef<string | null | undefined>(repoId);
  repoIdRef.current = repoId;
  const statusRef = useRef<VoiceStatus>("idle");
  statusRef.current = status;
  const conversationIdRef = useRef<string | null>(options?.conversationId ?? null);
  conversationIdRef.current = options?.conversationId ?? null;
  const onTurnCompleteRef = useRef(options?.onTurnComplete);
  onTurnCompleteRef.current = options?.onTurnComplete;
  const autoSpeakRef = useRef(options?.autoSpeak ?? true);
  autoSpeakRef.current = options?.autoSpeak ?? true;

  const stopAudio = useCallback(() => {
    audioPlayerRef?.current?.stop();
    playbackLockRef.current = null;
  }, [audioPlayerRef]);

  /** Abort everything in flight and invalidate every pending result. */
  const cancelCurrent = useCallback(() => {
    generationRef.current += 1;
    abortCtrlRef.current?.abort();
    abortCtrlRef.current = null;
    stopAudio();
  }, [stopAudio]);

  /** Start a new turn: cancels the previous one and returns its token. */
  const beginTurn = useCallback(() => {
    cancelCurrent();
    const ctrl = new AbortController();
    abortCtrlRef.current = ctrl;
    const gen = generationRef.current;
    setErrorMessage(null);
    setNotice(null);
    const origin: TurnOrigin = {
      conversationId: conversationIdRef.current,
      repoId: repoIdRef.current ?? null,
    };
    return { gen, ctrl, origin, isCurrent: () => generationRef.current === gen };
  }, [cancelCurrent]);

  const setError = useCallback((err: unknown) => {
    setStatus("error");
    setErrorMessage(err instanceof Error ? err.message : "Network error.");
    setErrorInfo(err instanceof ApiError ? { status: err.status, retryAfterS: err.retryAfterS } : null);
  }, []);

  const setTurnAudio = useCallback((turnId: string | null, audioState: TurnAudioState) => {
    if (turnId === null) return;
    setTurns((prev) => prev.map((t) => (t.turnId === turnId ? { ...t, audioState } : t)));
  }, []);

  // -------------------------------------------------------------------------
  // speak -> play. Never throws: failures degrade to text only (Req 12.7).
  // -------------------------------------------------------------------------

  const speakAndPlay = useCallback(
    async (
      text: string,
      turnId: string | null,
      turn: { gen: number; ctrl: AbortController; origin?: TurnOrigin; isCurrent: () => boolean },
    ) => {
      const spoken = speechText(text);
      if (!spoken) {
        setTurnAudio(turnId, "none");
        setStatus("idle");
        return;
      }
      setStatus("speaking");
      try {
        const response = await speak(spoken, turn.ctrl.signal);
        if (!turn.isCurrent()) {
          response.body?.cancel().catch(() => undefined);
          return;
        }
        if (!response.body) throw new TypeError("Speech response had no body.");

        // Playback lock: audio of an earlier generation must stop before this starts.
        if (playbackLockRef.current !== null && playbackLockRef.current !== turn.gen) {
          audioPlayerRef?.current?.stop();
        }
        playbackLockRef.current = turn.gen;
        try {
          const player = audioPlayerRef?.current;
          if (!player) throw new Error("Audio player is not available.");
          await player.play(response.body);
        } finally {
          if (playbackLockRef.current === turn.gen) playbackLockRef.current = null;
        }
        if (!turn.isCurrent()) return;
        setTurnAudio(turnId, "ready");
        setStatus("idle");
      } catch (err) {
        if (!turn.isCurrent() || isAbort(err)) return;
        setTurnAudio(turnId, "none");
        setNotice(NO_AUDIO_NOTICE);
        setStatus("idle");
      }
    },
    [audioPlayerRef, setTurnAudio],
  );

  // -------------------------------------------------------------------------
  // askText -> append turn -> speak
  // -------------------------------------------------------------------------

  const answerQuestion = useCallback(
    async (
      question: string,
      turn: { gen: number; ctrl: AbortController; origin?: TurnOrigin; isCurrent: () => boolean },
    ) => {
      setStatus("investigating");
      let answer: RAGAnswer;
      try {
        answer = await askText(repoIdRef.current, question, turn.ctrl.signal);
      } catch (err) {
        if (!turn.isCurrent() || isAbort(err)) return;
        setError(err);
        return;
      }
      if (!turn.isCurrent()) return;

      const record = toTurn(answer, question, turn.origin?.repoId ?? repoIdRef.current ?? null);
      const speakNow = autoSpeakRef.current;
      if (!speakNow) record.audioState = "none";
      setTurns((prev) => [...prev, record]);
      try {
        onTurnCompleteRef.current?.(record, turn.origin ?? { conversationId: null, repoId: record.repoId });
      } catch {
        // Saving a turn must never break the conversation.
      }
      if (!speakNow) {
        // Voice replies are off: no /tts/stream call, no notice. The answer stays as text.
        setStatus("idle");
        return;
      }
      await speakAndPlay(answer.text, record.turnId, turn);
    },
    [setError, speakAndPlay],
  );

  // -------------------------------------------------------------------------
  // Entry points
  // -------------------------------------------------------------------------

  const onBlobReady = useCallback(
    (blob: Blob) => {
      const turn = beginTurn();
      setStatus("transcribing");
      void (async () => {
        let question: string;
        try {
          question = (await transcribeOnly(blob, turn.ctrl.signal)).question.trim();
        } catch (err) {
          if (!turn.isCurrent() || isAbort(err)) return;
          setError(err);
          return;
        }
        if (!turn.isCurrent()) return;
        if (!question) {
          setError(new Error("Audio payload is empty"));
          return;
        }
        await answerQuestion(question, turn);
      })();
    },
    [beginTurn, answerQuestion, setError],
  );

  const askTyped = useCallback(
    (question: string) => {
      const trimmed = question.trim();
      if (!trimmed) return;
      const turn = beginTurn();
      void answerQuestion(trimmed, turn);
    },
    [beginTurn, answerQuestion],
  );

  const replay = useCallback(
    (turnIdOrText: string) => {
      const known = turnsRef.current.find((t) => t.turnId === turnIdOrText);
      const text = known ? known.ghostText : turnIdOrText;
      const turn = beginTurn();
      void speakAndPlay(text, known ? known.turnId : null, turn);
    },
    [beginTurn, speakAndPlay],
  );

  const stop = useCallback(() => {
    cancelCurrent();
    setStatus("idle");
    setErrorMessage(null);
  }, [cancelCurrent]);

  const hydrate = useCallback(
    (restored: VoiceTurn[]) => {
      cancelCurrent();
      setTurns(restored);
      setStatus("idle");
      setErrorMessage(null);
      setNotice(null);
    },
    [cancelCurrent],
  );

  const startRecording = useCallback(() => {
    if (statusRef.current !== "idle" && statusRef.current !== "error") return;
    cancelCurrent();
    setErrorMessage(null);
    setNotice(null);
    setStatus("listening");
  }, [cancelCurrent]);

  const stopRecording = useCallback(() => {
    if (statusRef.current === "listening") {
      setStatus("idle");
    } else {
      stop();
    }
  }, [stop]);

  // Switching repository cancels the in-flight turn (Req 12.5).
  const previousRepoRef = useRef(repoId);
  useEffect(() => {
    if (previousRepoRef.current === repoId) return;
    previousRepoRef.current = repoId;
    cancelCurrent();
    setStatus("idle");
    setErrorMessage(null);
  }, [repoId, cancelCurrent]);

  // Cancel everything on unmount.
  useEffect(
    () => () => {
      generationRef.current += 1;
      abortCtrlRef.current?.abort();
      audioPlayerRef?.current?.stop();
    },
    [audioPlayerRef],
  );

  const last = turns.length > 0 ? turns[turns.length - 1] : null;

  return {
    status,
    errorMessage,
    errorStatus: errorMessage !== null && errorInfo ? errorInfo.status : null,
    errorRetryAfterS: errorMessage !== null && errorInfo ? errorInfo.retryAfterS : null,
    notice,
    transcript: last ? last.userText : null,
    ghostText: last ? last.ghostText : null,
    turns,
    startRecording,
    stopRecording,
    onBlobReady,
    askTyped,
    stop,
    replay,
    hydrate,
  };
}
