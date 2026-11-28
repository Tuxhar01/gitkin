/**
 * AudioPlayer.tsx
 *
 * Streams audio/mpeg chunks from a ReadableStream<Uint8Array> into an
 * <audio> element via the MediaSource API, enabling progressive playback
 * without buffering the entire response in memory first.
 *
 * Usage:
 *   const ref = useRef<AudioPlayerHandle>(null);
 *   <AudioPlayer ref={ref} onError={(e) => console.error(e)} />
 *   ref.current?.play(stream);
 *
 * Requirements: 4.1, 4.3, 4.5
 */

import {
  forwardRef,
  useImperativeHandle,
  useRef,
  useCallback,
} from "react";

// ---------------------------------------------------------------------------
// Public handle type (exposed via forwardRef)
// ---------------------------------------------------------------------------

export interface AudioPlayerHandle {
  /**
   * Begin streaming and playing audio from the given ReadableStream.
   * If a stream is already playing it is aborted cleanly before the new
   * one starts.
   */
  play(stream: ReadableStream<Uint8Array>): void;
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface AudioPlayerProps {
  onError?: (error: Error) => void;
  /** Called with true when audio starts playing and false when it pauses or ends. */
  onPlaybackChange?: (playing: boolean) => void;
}

// ---------------------------------------------------------------------------
// MIME type for the SourceBuffer
// MediaSource requires an exact codec string; audio/mpeg covers MP3.
// ---------------------------------------------------------------------------

const MIME_TYPE = "audio/mpeg";

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

const AudioPlayer = forwardRef<AudioPlayerHandle, AudioPlayerProps>(
  function AudioPlayer({ onError, onPlaybackChange }, ref) {
    const audioRef = useRef<HTMLAudioElement | null>(null);

    /**
     * Each play() call gets its own AbortController. When a new play() arrives
     * while the previous stream is still running, we abort the old controller
     * which signals the pump loop to stop and tears down the old MediaSource.
     */
    const abortCtrlRef = useRef<AbortController | null>(null);

    // -----------------------------------------------------------------------
    // Core streaming logic
    // -----------------------------------------------------------------------

    const startStream = useCallback(
      (stream: ReadableStream<Uint8Array>) => {
        // Abort any in-flight stream from a prior play() call.
        if (abortCtrlRef.current) {
          abortCtrlRef.current.abort();
        }
        const ctrl = new AbortController();
        abortCtrlRef.current = ctrl;
        const { signal } = ctrl;

        const audio = audioRef.current;
        if (!audio) {
          onError?.(new Error("AudioPlayer: <audio> element is not mounted"));
          return;
        }

        // Check MediaSource support before proceeding.
        if (typeof MediaSource === "undefined") {
          onError?.(new Error("AudioPlayer: MediaSource API is not supported in this browser"));
          return;
        }

        if (!MediaSource.isTypeSupported(MIME_TYPE)) {
          onError?.(new Error(`AudioPlayer: MIME type "${MIME_TYPE}" is not supported`));
          return;
        }

        // Revoke any previous object URL to avoid memory leaks.
        const prevSrc = audio.src;
        if (prevSrc && prevSrc.startsWith("blob:")) {
          URL.revokeObjectURL(prevSrc);
        }

        const mediaSource = new MediaSource();
        audio.src = URL.createObjectURL(mediaSource);

        // ----------------------------------------------------------------
        // Pump: reads chunks from the ReadableStream and feeds them into
        // the SourceBuffer one at a time, waiting for each `updateend`
        // event before appending the next chunk to avoid InvalidStateError.
        // ----------------------------------------------------------------

        const pump = async () => {
          let sourceBuffer: SourceBuffer | null = null;

          try {
            // Wait for MediaSource to become open before adding a SourceBuffer.
            await new Promise<void>((resolve, reject) => {
              if (mediaSource.readyState === "open") {
                resolve();
                return;
              }
              const onOpen = () => {
                mediaSource.removeEventListener("sourceopen", onOpen);
                mediaSource.removeEventListener("error", onErr);
                resolve();
              };
              const onErr = () => {
                mediaSource.removeEventListener("sourceopen", onOpen);
                mediaSource.removeEventListener("error", onErr);
                reject(new Error("AudioPlayer: MediaSource failed to open"));
              };
              mediaSource.addEventListener("sourceopen", onOpen);
              mediaSource.addEventListener("error", onErr);
            });

            if (signal.aborted) return;

            sourceBuffer = mediaSource.addSourceBuffer(MIME_TYPE);

            // Helper: wait for the SourceBuffer to finish its current update.
            const waitForUpdateEnd = () =>
              new Promise<void>((resolve, reject) => {
                if (!sourceBuffer!.updating) {
                  resolve();
                  return;
                }
                const onEnd = () => {
                  sourceBuffer!.removeEventListener("updateend", onEnd);
                  sourceBuffer!.removeEventListener("error", onErr);
                  resolve();
                };
                const onErr = () => {
                  sourceBuffer!.removeEventListener("updateend", onEnd);
                  sourceBuffer!.removeEventListener("error", onErr);
                  reject(new Error("AudioPlayer: SourceBuffer update error"));
                };
                sourceBuffer!.addEventListener("updateend", onEnd);
                sourceBuffer!.addEventListener("error", onErr);
              });

            const reader = stream.getReader();

            try {
              while (true) {
                if (signal.aborted) break;

                const { done, value } = await reader.read();

                if (signal.aborted) {
                  reader.cancel();
                  break;
                }

                if (done) break;

                // Wait for any pending update before appending the next chunk.
                await waitForUpdateEnd();
                if (signal.aborted) {
                  reader.cancel();
                  break;
                }

                // Slice to guarantee a plain ArrayBuffer (TypeScript strict
                // lib rejects Uint8Array<ArrayBufferLike> as BufferSource).
                sourceBuffer.appendBuffer(value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength) as ArrayBuffer);

                // Start playback as soon as the first chunk is buffered.
                if (audio.paused && audio.readyState >= 2 /* HAVE_CURRENT_DATA */) {
                  audio.play().catch(() => {
                    // Autoplay may be blocked; not fatal — user can interact.
                  });
                }
              }

              // All chunks consumed — wait for the last update to finish then
              // signal end-of-stream so the browser knows the response is complete.
              if (!signal.aborted && mediaSource.readyState === "open") {
                await waitForUpdateEnd();
                mediaSource.endOfStream();
              }

              // Trigger playback if it hasn't started yet (small responses).
              if (!signal.aborted && audio.paused) {
                audio.play().catch(() => {
                  // Autoplay policy; non-fatal.
                });
              }
            } finally {
              reader.releaseLock();
            }
          } catch (err) {
            if (signal.aborted) {
              // Intentional abort — not an error worth surfacing.
              return;
            }
            const error =
              err instanceof Error
                ? err
                : new Error("AudioPlayer: unknown streaming error");
            onError?.(error);

            // Try to end the stream cleanly so the <audio> element is not
            // left in a broken state.
            try {
              if (mediaSource.readyState === "open") {
                mediaSource.endOfStream("decode");
              }
            } catch {
              // Ignore secondary errors during cleanup.
            }
          }
        };

        // Start pumping. Errors surface via onError, not unhandled rejections.
        pump().catch((err: unknown) => {
          if (!signal.aborted) {
            onError?.(
              err instanceof Error
                ? err
                : new Error("AudioPlayer: pump failure")
            );
          }
        });

        // If the caller aborts mid-stream, also pause the audio element.
        signal.addEventListener("abort", () => {
          audio.pause();
          if (mediaSource.readyState === "open") {
            try {
              mediaSource.endOfStream();
            } catch {
              // Already closed.
            }
          }
        });
      },
      [onError]
    );

    // -----------------------------------------------------------------------
    // Expose play() to the parent via ref
    // -----------------------------------------------------------------------

    useImperativeHandle(
      ref,
      () => ({
        play(stream: ReadableStream<Uint8Array>) {
          startStream(stream);
        },
      }),
      [startStream]
    );

    // -----------------------------------------------------------------------
    // Render — a plain <audio> element; styling is left to the parent.
    // -----------------------------------------------------------------------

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
  }
);

AudioPlayer.displayName = "AudioPlayer";

export default AudioPlayer;
