/**
 * AudioPlayer.tsx
 *
 * Plays audio/mpeg from a ReadableStream<Uint8Array> in a hidden <audio> element.
 *
 * Primary path: MediaSource. Chunks go through one per-session operation queue.
 * `processQueue()` starts exactly one operation (an append, or the final
 * `endOfStream`) and only when the SourceBuffer is not `updating`, the session is
 * current and the MediaSource is "open". It resumes on that buffer's `updateend`.
 * No timers or polling are used for synchronization.
 *
 * Fallback path: every chunk is also kept in memory. When MediaSource is missing,
 * `addSourceBuffer` throws, or an append or SourceBuffer error happens mid-stream,
 * the MediaSource is torn down, the rest of the stream is read to completion and
 * the complete audio is played from a `blob:` URL on the same element.
 *
 * Sessions: Stop, Replay, a new play() and unmount all invalidate the current
 * session. Every callback checks `session.closed` first. Teardown is idempotent:
 * it cancels the reader, removes every listener, revokes each object URL once,
 * resets the element and settles the promise once.
 *
 * Usage:
 *   const ref = useRef<AudioPlayerHandle>(null);
 *   <AudioPlayer ref={ref} />
 *   await ref.current?.play(stream);   // resolves on natural end or stop
 *   ref.current?.stop();
 *
 * Requirements: 4.1, 4.3, 4.5, 12.2, 12.6, 66.1-66.9
 */

import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef } from "react";

// ---------------------------------------------------------------------------
// Public types
// ---------------------------------------------------------------------------

/** Unrecoverable audio failure. `message` is user-friendly; `cause` holds the raw details. */
export class AudioPlaybackError extends Error {
  readonly cause: unknown;

  constructor(message = "Audio playback failed.", cause?: unknown) {
    super(message);
    this.name = "AudioPlaybackError";
    this.cause = cause;
  }
}

export interface AudioPlayerHandle {
  /**
   * Stream and play audio from the given ReadableStream. Any audio already
   * playing is stopped first.
   *
   * Resolves when playback ends naturally or is stopped. Rejects only with an
   * AudioPlaybackError when the audio cannot be played at all.
   */
  play(stream: ReadableStream<Uint8Array>): Promise<void>;
  /** Abort the current stream, pause the element and release its resources. */
  stop(): void;
}

export interface AudioPlayerProps {
  onError?: (error: Error) => void;
  /** Called with true when audio starts playing and false when it pauses or ends. */
  onPlaybackChange?: (playing: boolean) => void;
}

// MediaSource requires an exact codec string; audio/mpeg covers MP3.
const MIME_TYPE = "audio/mpeg";
const FRIENDLY_MESSAGE = "Audio playback failed.";
// Safety-net bounds only. Synchronization is event driven.
const SOURCEOPEN_TIMEOUT_MS = 3000;
const APPEND_TIMEOUT_MS = 5000;

interface Session {
  /** Set once by teardown. Every callback returns immediately when true. */
  closed: boolean;
  mode: "ms" | "blob";
  reader: ReadableStreamDefaultReader<Uint8Array> | null;
  /** Every chunk received, in order, for the Blob fallback. */
  chunks: Array<Uint8Array<ArrayBuffer>>;
  /** Chunks not yet appended to the SourceBuffer. */
  queue: Array<Uint8Array<ArrayBuffer>>;
  streamDone: boolean;
  endOfStreamDone: boolean;
  playRequested: boolean;
  blobPlaying: boolean;
  mediaSource: MediaSource | null;
  sourceBuffer: SourceBuffer | null;
  /** Object URL currently owned (MediaSource first, then the Blob). */
  url: string | null;
  /** Removes the MediaSource and SourceBuffer listeners. */
  detachMs: (() => void) | null;
  /** Removes the <audio> ended and error listeners. */
  detachAudio: (() => void) | null;
  resolve: () => void;
  reject: (err: Error) => void;
  settled: boolean;
  /** Single session-scoped stall watchdog (sourceopen or in-flight append). */
  timer: ReturnType<typeof setTimeout> | null;
}

function clearWatchdog(session: Session) {
  if (session.timer !== null) {
    clearTimeout(session.timer);
    session.timer = null;
  }
}

const AudioPlayer = forwardRef<AudioPlayerHandle, AudioPlayerProps>(
  function AudioPlayer({ onError, onPlaybackChange }, ref) {
    const audioRef = useRef<HTMLAudioElement | null>(null);
    const sessionRef = useRef<Session | null>(null);
    const onErrorRef = useRef(onError);
    onErrorRef.current = onError;

    const revokeUrl = useCallback((session: Session) => {
      if (!session.url) return;
      const url = session.url;
      session.url = null;
      try {
        URL.revokeObjectURL(url);
      } catch {
        // Not available in every environment.
      }
    }, []);

    const resetAudio = useCallback(() => {
      const audio = audioRef.current;
      if (!audio) return;
      try {
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
      } catch {
        // jsdom and some browsers do not implement these; ignore.
      }
    }, []);

    /** Idempotent. Optionally rejects the play() promise with `error`. */
    const teardown = useCallback(
      (session: Session, error?: Error) => {
        if (session.closed) return;
        session.closed = true;
        clearWatchdog(session);
        if (sessionRef.current === session) sessionRef.current = null;

        session.detachMs?.();
        session.detachMs = null;
        session.detachAudio?.();
        session.detachAudio = null;

        const reader = session.reader;
        session.reader = null;
        reader?.cancel().catch(() => undefined);

        session.queue.length = 0;
        session.chunks = [];
        session.sourceBuffer = null;
        session.mediaSource = null;

        // Detaching the source (not endOfStream) is what releases the MediaSource.
        resetAudio();
        revokeUrl(session);

        if (!session.settled) {
          session.settled = true;
          if (error) session.reject(error);
          else session.resolve();
        }
      },
      [resetAudio, revokeUrl],
    );

    const fail = useCallback(
      (session: Session, cause: unknown) => {
        if (session.closed) return;
        const error =
          cause instanceof AudioPlaybackError ? cause : new AudioPlaybackError(FRIENDLY_MESSAGE, cause);
        onErrorRef.current?.(error);
        teardown(session, error);
      },
      [teardown],
    );

    const stop = useCallback(() => {
      const session = sessionRef.current;
      if (session) teardown(session);
    }, [teardown]);

    const requestPlay = useCallback(
      (session: Session) => {
        const audio = audioRef.current;
        if (session.closed || session.playRequested || !audio) return;
        session.playRequested = true;
        try {
          const result = audio.play() as Promise<void> | undefined;
          result?.catch((err: unknown) => {
            if (!session.closed) fail(session, err);
          });
        } catch (err) {
          fail(session, err);
        }
      },
      [fail],
    );

    /** Play the complete audio from a Blob URL. Called once the stream is fully read. */
    const startBlob = useCallback(
      (session: Session) => {
        const audio = audioRef.current;
        if (session.closed || session.blobPlaying || !audio) return;
        try {
          const blob = new Blob(session.chunks, { type: MIME_TYPE });
          if (blob.size === 0) throw new Error("The speech stream was empty.");
          session.url = URL.createObjectURL(blob);
          session.blobPlaying = true;
          session.playRequested = false;
          audio.src = session.url;
        } catch (err) {
          fail(session, err);
          return;
        }
        requestPlay(session);
      },
      [fail, requestPlay],
    );

    /** Leave the MediaSource path. Keeps the chunks and the reader. */
    const switchToBlob = useCallback(
      (session: Session, cause: unknown) => {
        if (session.closed || session.mode === "blob") return;
        session.mode = "blob";
        clearWatchdog(session);
        session.detachMs?.();
        session.detachMs = null;
        session.queue.length = 0;
        session.sourceBuffer = null;
        session.mediaSource = null;
        resetAudio();
        revokeUrl(session);
        void cause;
        if (session.streamDone) startBlob(session);
      },
      [resetAudio, revokeUrl, startBlob],
    );

    /** Runs at most one operation, and only when it is safe. */
    const processQueue = useCallback(
      (session: Session) => {
        if (session.closed || session.mode !== "ms") return;
        const { sourceBuffer, mediaSource } = session;
        if (!sourceBuffer || !mediaSource || session.endOfStreamDone) return;
        if (sourceBuffer.updating) return;
        if (mediaSource.readyState === "closed") {
          switchToBlob(session, new Error("MediaSource closed mid-stream"));
          return;
        }
        if (mediaSource.readyState !== "open") return;

        const chunk = session.queue.shift();
        if (chunk) {
          try {
            sourceBuffer.appendBuffer(chunk);
            clearWatchdog(session);
            session.timer = setTimeout(() => {
              session.timer = null;
              if (!session.closed) switchToBlob(session, new Error("append stalled"));
            }, APPEND_TIMEOUT_MS);
          } catch (err) {
            switchToBlob(session, err);
          }
          return;
        }
        if (session.streamDone) {
          try {
            mediaSource.endOfStream();
          } catch (err) {
            switchToBlob(session, err);
            return;
          }
          session.endOfStreamDone = true;
          // No more operations: drop the SourceBuffer listeners now.
          session.detachMs?.();
          session.detachMs = null;
          requestPlay(session);
        }
      },
      [switchToBlob, requestPlay],
    );

    const play = useCallback(
      (stream: ReadableStream<Uint8Array>): Promise<void> => {
        stop();

        return new Promise<void>((resolve, reject) => {
          const session: Session = {
            closed: false,
            mode: "ms",
            reader: null,
            chunks: [],
            queue: [],
            streamDone: false,
            endOfStreamDone: false,
            playRequested: false,
            blobPlaying: false,
            mediaSource: null,
            sourceBuffer: null,
            url: null,
            detachMs: null,
            detachAudio: null,
            resolve,
            reject,
            settled: false,
            timer: null,
          };

          const audio = audioRef.current;
          if (!audio) {
            const err = new AudioPlaybackError(FRIENDLY_MESSAGE, new Error("<audio> element is not mounted"));
            onErrorRef.current?.(err);
            session.closed = true;
            session.settled = true;
            stream.cancel().catch(() => undefined);
            reject(err);
            return;
          }

          sessionRef.current = session;

          try {
            session.reader = stream.getReader();
          } catch (err) {
            fail(session, err);
            return;
          }

          // Audio element events of this session only.
          const onEnded = () => {
            if (session.closed) return;
            // `ended` is only meaningful once the whole audio was handed to the element.
            const complete = session.mode === "blob" ? session.blobPlaying : session.endOfStreamDone;
            if (complete) teardown(session);
          };
          const onAudioError = () => {
            if (session.closed) return;
            if (session.mode === "ms") switchToBlob(session, new Error("audio element error"));
            else if (session.blobPlaying) fail(session, new Error("audio element error"));
          };
          audio.addEventListener("ended", onEnded);
          audio.addEventListener("error", onAudioError);
          session.detachAudio = () => {
            audio.removeEventListener("ended", onEnded);
            audio.removeEventListener("error", onAudioError);
          };

          // MediaSource setup. Any failure here selects the Blob fallback.
          const setupMediaSource = () => {
            if (typeof MediaSource === "undefined" || !MediaSource.isTypeSupported(MIME_TYPE)) {
              session.mode = "blob";
              return;
            }
            try {
              const mediaSource = new MediaSource();
              session.mediaSource = mediaSource;
              session.url = URL.createObjectURL(mediaSource);

              const onUpdateEnd = () => {
                if (session.closed || session.mode !== "ms") return;
                clearWatchdog(session);
                requestPlay(session);
                processQueue(session);
              };
              const onSbError = () => switchToBlob(session, new Error("SourceBuffer error"));
              const onSbAbort = () => switchToBlob(session, new Error("SourceBuffer abort"));
              const onSourceClose = () => {
                if (!session.endOfStreamDone) switchToBlob(session, new Error("MediaSource closed"));
              };
              const onMsError = () => switchToBlob(session, new Error("MediaSource error"));

              const onSourceOpen = () => {
                if (session.closed || session.mode !== "ms" || session.sourceBuffer) return;
                clearWatchdog(session);
                try {
                  const sb = mediaSource.addSourceBuffer(MIME_TYPE);
                  session.sourceBuffer = sb;
                  sb.addEventListener("updateend", onUpdateEnd);
                  sb.addEventListener("error", onSbError);
                  sb.addEventListener("abort", onSbAbort);
                  const prev = session.detachMs;
                  session.detachMs = () => {
                    sb.removeEventListener("updateend", onUpdateEnd);
                    sb.removeEventListener("error", onSbError);
                    sb.removeEventListener("abort", onSbAbort);
                    prev?.();
                  };
                } catch (err) {
                  switchToBlob(session, err);
                  return;
                }
                processQueue(session);
              };

              mediaSource.addEventListener("sourceopen", onSourceOpen);
              mediaSource.addEventListener("sourceclose", onSourceClose);
              mediaSource.addEventListener("error", onMsError);
              session.detachMs = () => {
                mediaSource.removeEventListener("sourceopen", onSourceOpen);
                mediaSource.removeEventListener("sourceclose", onSourceClose);
                mediaSource.removeEventListener("error", onMsError);
              };

              session.timer = setTimeout(() => {
                session.timer = null;
                if (!session.closed && !session.sourceBuffer) switchToBlob(session, new Error("sourceopen timeout"));
              }, SOURCEOPEN_TIMEOUT_MS);
              audio.src = session.url;
              if (mediaSource.readyState === "open") onSourceOpen();
            } catch (err) {
              switchToBlob(session, err);
            }
          };

          // Read the whole stream once. Chunks are kept for the Blob fallback.
          const reader = session.reader;
          const run = async () => {
            try {
              for (;;) {
                const { done, value } = await reader.read();
                if (session.closed) return;
                if (done) break;
                if (!value || value.byteLength === 0) continue;
                const bytes = value.slice();
                session.chunks.push(bytes);
                if (session.mode === "ms") {
                  session.queue.push(bytes);
                  processQueue(session);
                }
              }
              session.streamDone = true;
              if (session.mode === "ms") processQueue(session);
              else startBlob(session);
            } catch (err) {
              if (!session.closed) fail(session, err);
            } finally {
              try {
                reader.releaseLock();
              } catch {
                // A cancel may still be pending.
              }
            }
          };

          setupMediaSource();
          void run();
        });
      },
      [stop, teardown, fail, processQueue, switchToBlob, startBlob, requestPlay],
    );

    useImperativeHandle(ref, () => ({ play, stop }), [play, stop]);

    // Release everything when the component unmounts.
    useEffect(() => stop, [stop]);

    return (
      <audio
        ref={audioRef}
        style={{ display: "none" }}
        aria-hidden="true"
        onPlaying={() => onPlaybackChange?.(true)}
        onPause={() => onPlaybackChange?.(false)}
        onEnded={() => onPlaybackChange?.(false)}
        onEmptied={() => onPlaybackChange?.(false)}
      />
    );
  },
);

AudioPlayer.displayName = "AudioPlayer";

export default AudioPlayer;
