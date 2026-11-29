import { useCallback, useEffect, useRef, useState } from "react";
import "./MicRecorder.css";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface MicRecorderProps {
  onRecordingComplete: (blob: Blob) => void;
  onError?: (error: Error) => void;
  disabled?: boolean;
  /** Called with true when recording starts and false when it ends. */
  onRecordingChange?: (recording: boolean) => void;
  /** Increment to discard an active recording without delivering a Blob. */
  discardToken?: number;
}

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

type RecorderState = "idle" | "requesting" | "recording";

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * MicRecorder
 *
 * Requests microphone permission, records audio with the MediaRecorder API,
 * and delivers a single `audio/webm` Blob to `onRecordingComplete` when the
 * user stops recording.
 *
 * Requirements: 2.1
 */
export default function MicRecorder({
  onRecordingComplete,
  onError,
  disabled = false,
  onRecordingChange,
  discardToken = 0,
}: MicRecorderProps) {
  const [state, setState] = useState<RecorderState>("idle");
  const discardRef = useRef(false);

  // Report recording state changes to the parent.
  const onRecordingChangeRef = useRef(onRecordingChange);
  onRecordingChangeRef.current = onRecordingChange;
  const isRecordingState = state === "recording";
  useEffect(() => {
    onRecordingChangeRef.current?.(isRecordingState);
  }, [isRecordingState]);

  // Discard the active recording when the parent bumps discardToken.
  const lastTokenRef = useRef(discardToken);
  useEffect(() => {
    if (lastTokenRef.current === discardToken) return;
    lastTokenRef.current = discardToken;
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      discardRef.current = true;
      recorder.stop();
    }
  }, [discardToken]);

  // Persist MediaRecorder and stream across renders without triggering
  // re-renders themselves — only `state` drives the UI.
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  // Stop the stream tracks and clean up refs.
  const releaseStream = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    mediaRecorderRef.current = null;
    chunksRef.current = [];
  }, []);

  // Clean up on unmount so we never leak microphone access.
  useEffect(() => {
    return () => {
      releaseStream();
    };
  }, [releaseStream]);

  // -------------------------------------------------------------------------
  // Start recording
  // -------------------------------------------------------------------------

  const startRecording = useCallback(async () => {
    if (disabled || state !== "idle") return;

    setState("requesting");

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      setState("idle");
      const error =
        err instanceof Error
          ? err
          : new Error("Microphone permission denied or unavailable.");
      onError?.(error);
      return;
    }

    streamRef.current = stream;
    chunksRef.current = [];

    // Pick the best supported MIME type. `audio/webm` is the required format;
    // fall back to the browser default (which is typically webm anyway) if the
    // explicit codec variant is not supported.
    const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus"
      : MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : "";

    let recorder: MediaRecorder;
    try {
      recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
    } catch (err) {
      releaseStream();
      setState("idle");
      const error =
        err instanceof Error
          ? err
          : new Error("MediaRecorder could not be initialised.");
      onError?.(error);
      return;
    }

    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) {
        chunksRef.current.push(event.data);
      }
    };

    recorder.onstop = () => {
      const discarded = discardRef.current;
      discardRef.current = false;
      const blob = new Blob(chunksRef.current, { type: "audio/webm" });
      releaseStream();
      setState("idle");
      if (!discarded) onRecordingComplete(blob);
    };

    recorder.onerror = (event) => {
      releaseStream();
      setState("idle");
      // The MediaRecorder error event carries a `error` property in most
      // browsers but TypeScript's lib.dom.d.ts types it as plain `Event`.
      // Cast carefully and fall back to a generic message when absent.
      const domError = (event as Event & { error?: DOMException }).error;
      const error = domError ?? new Error("MediaRecorder encountered an error.");
      onError?.(error);
    };

    mediaRecorderRef.current = recorder;

    // Request a data chunk at least every 250 ms so `ondataavailable` fires
    // regularly and the caller gets data even after a very short recording.
    recorder.start(250);
    setState("recording");
  }, [disabled, state, onRecordingComplete, onError, releaseStream]);

  // -------------------------------------------------------------------------
  // Stop recording
  // -------------------------------------------------------------------------

  const stopRecording = useCallback(() => {
    if (state !== "recording" || !mediaRecorderRef.current) return;
    mediaRecorderRef.current.stop();
    // `onstop` above handles state transition and blob delivery.
  }, [state]);

  // -------------------------------------------------------------------------
  // Toggle handler
  // -------------------------------------------------------------------------

  const handleClick = useCallback(() => {
    if (state === "idle") {
      startRecording();
    } else if (state === "recording") {
      stopRecording();
    }
    // "requesting" — do nothing; waiting for the browser permission prompt.
  }, [state, startRecording, stopRecording]);

  // -------------------------------------------------------------------------
  // Derived UI values
  // -------------------------------------------------------------------------

  const isRecording = state === "recording";
  const isRequesting = state === "requesting";
  const isDisabled = disabled || isRequesting;

  const label = isRecording
    ? "Listening… press again to send"
    : isRequesting
      ? "Waiting for microphone permission…"
      : "Press to ask the ghost";

  const ariaLabel = isRecording ? "Stop recording" : "Start recording";

  return (
    <div className="mic-recorder">
      <button
        type="button"
        className={[
          "mic-recorder__button",
          isRecording ? "mic-recorder__button--recording" : "",
          isDisabled ? "mic-recorder__button--disabled" : "",
        ]
          .filter(Boolean)
          .join(" ")}
        onClick={handleClick}
        disabled={isDisabled}
        aria-label={ariaLabel}
        aria-pressed={isRecording}
      >
        {/* Microphone SVG icon */}
        <svg
          className="mic-recorder__icon"
          viewBox="0 0 24 24"
          aria-hidden="true"
          focusable="false"
          xmlns="http://www.w3.org/2000/svg"
        >
          <path d="M12 1a4 4 0 0 1 4 4v7a4 4 0 0 1-8 0V5a4 4 0 0 1 4-4z" />
          <path d="M6.5 10.5A5.5 5.5 0 0 0 17.5 10.5" />
          <line x1="12" y1="22" x2="12" y2="17.5" />
          <path d="M9 22h6" />
        </svg>

        {/* Pulse ring shown while recording */}
        {isRecording && (
          <span className="mic-recorder__pulse" aria-hidden="true" />
        )}
      </button>

      <span className="mic-recorder__label" aria-live="polite">
        {label}
      </span>
    </div>
  );
}
