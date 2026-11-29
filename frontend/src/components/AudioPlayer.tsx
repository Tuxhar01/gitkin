/**
 * AudioPlayer.tsx
 *
 * Streams audio/mpeg chunks from a ReadableStream<Uint8Array> into an
 * <audio> element via the MediaSource API, enabling progressive playback
 * without buffering the entire response in memory first.
 *
 * Usage:
 *   const ref = useRef<AudioPlayerHandle>(null);
 *   <AudioPlayer ref={ref} />
 *   await ref.current?.play(stream);   // resolves when playback ends or is stopped
 *   ref.current?.stop();               // halts playback and releases resources
 *
 * Requirements: 4.1, 4.3, 4.5, 12.2, 12.6
 */

import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef } from "react";

// ---------------------------------------------------------------------------
// Public handle type (exposed via forwardRef)
// ---------------------------------------------------------------------------

export interface AudioPlayerHandle {
  /**
   * Stream and play audio from the given ReadableStream. Any audio already
   * playing is stopped first.
   *
   * The promise resolves when playback finishes or is stopped, and rejects
   * when the stream cannot be played (unsupported MediaSource, stream error,
   * or the browser rejecting `audio.play()`).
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

interface Session {
  ctrl: AbortController;
  mediaSource: MediaSource | null;
  url: string | null;
  resolve: () => void;
  reject: (err: Error) => void;
  settled: boolean;
}

const AudioPlayer = forwardRef<AudioPlayerHandle, AudioPlayerProps>(
  function AudioPlayer({ onError, onPlaybackChange }, ref) {
    const audioRef = useRef<HTMLAudioElement | null>(null);
    const sessionRef = useRef<Session | null>(null);
    const onErrorRef = useRef(onError);
    onErrorRef.current = onError;

    /** Tear down a session: abort the pump, release the element, MediaSource and URL. */
    const teardown = useCallback((session: Session) => {
      session.ctrl.abort();
      const audio = audioRef.current;
      if (audio && sessionRef.current === session) {
        audio.pause();
        audio.removeAttribute("src");
        try {
          audio.load();
        } catch {
          // jsdom and some browsers do not implement load(); ignore.
        }
      }
      const ms = session.mediaSource;
      if (ms && ms.readyState === "open") {
        try {
          ms.endOfStream();
        } catch {
          // Already closed or a SourceBuffer is mid-update.
        }
      }
      session.mediaSource = null;
      if (session.url) {
        URL.revokeObjectURL(session.url);
        session.url = null;
      }
      if (sessionRef.current === session) sessionRef.current = null;
      if (!session.settled) {
        session.settled = true;
        session.resolve();
      }
    }, []);

    const fail = useCallback(
      (session: Session, error: Error) => {
        if (session.settled) return;
        if (session.ctrl.signal.aborted) return;
        onErrorRef.current?.(error);
        // Mark settled first so teardown() does not resolve the promise.
        session.settled = true;
        teardown(session);
        session.reject(error);
      },
      [teardown],
    );

    const stop = useCallback(() => {
      const session = sessionRef.current;
      if (session) teardown(session);
    }, [teardown]);

    const play = useCallback(
      (stream: ReadableStream<Uint8Array>): Promise<void> => {
        stop();

        return new Promise<void>((resolve, reject) => {
          const ctrl = new AbortController();
          const { signal } = ctrl;
          const session: Session = {
            ctrl,
            mediaSource: null,
            url: null,
            resolve,
            reject,
            settled: false,
          };

          const audio = audioRef.current;
          if (!audio) {
            const err = new Error("AudioPlayer: <audio> element is not mounted");
            onErrorRef.current?.(err);
            session.settled = true;
            stream.cancel().catch(() => undefined);
            reject(err);
            return;
          }
          if (typeof MediaSource === "undefined" || !MediaSource.isTypeSupported(MIME_TYPE)) {
            const err = new Error("AudioPlayer: audio/mpeg streaming is not supported in this browser");
            onErrorRef.current?.(err);
            session.settled = true;
            stream.cancel().catch(() => undefined);
            reject(err);
            return;
          }

          sessionRef.current = session;
          const mediaSource = new MediaSource();
          session.mediaSource = mediaSource;
          session.url = URL.createObjectURL(mediaSource);
          audio.src = session.url;

          // Resolve when the element finishes naturally.
          const onEnded = () => {
            audio.removeEventListener("ended", onEnded);
            teardown(session);
          };
          audio.addEventListener("ended", onEnded);
          signal.addEventListener("abort", () => audio.removeEventListener("ended", onEnded));

          const startPlayback = () => {
            if (signal.aborted || !audio.paused) return;
            audio.play().catch((err: unknown) => {
              fail(session, err instanceof Error ? err : new Error("Audio playback was rejected"));
            });
          };

          const pump = async () => {
            await new Promise<void>((res, rej) => {
              if (mediaSource.readyState === "open") return res();
              mediaSource.addEventListener("sourceopen", () => res(), { once: true });
              mediaSource.addEventListener(
                "error",
                () => rej(new Error("AudioPlayer: MediaSource failed to open")),
                { once: true },
              );
            });
            if (signal.aborted) {
              stream.cancel().catch(() => undefined);
              return;
            }

            const sourceBuffer = mediaSource.addSourceBuffer(MIME_TYPE);
            const waitForUpdateEnd = () =>
              new Promise<void>((res, rej) => {
                if (!sourceBuffer.updating) return res();
                sourceBuffer.addEventListener("updateend", () => res(), { once: true });
                sourceBuffer.addEventListener(
                  "error",
                  () => rej(new Error("AudioPlayer: SourceBuffer update error")),
                  { once: true },
                );
              });

            const reader = stream.getReader();
            const onAbort = () => {
              reader.cancel().catch(() => undefined);
            };
            signal.addEventListener("abort", onAbort);
            try {
              while (!signal.aborted) {
                const { done, value } = await reader.read();
                if (done || signal.aborted) break;
                await waitForUpdateEnd();
                if (signal.aborted) break;
                sourceBuffer.appendBuffer(
                  value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength) as ArrayBuffer,
                );
                if (audio.readyState >= 2) startPlayback();
              }
              if (!signal.aborted && mediaSource.readyState === "open") {
                await waitForUpdateEnd();
                mediaSource.endOfStream();
                startPlayback();
              }
            } finally {
              signal.removeEventListener("abort", onAbort);
              try {
                reader.releaseLock();
              } catch {
                // A cancel may still be pending.
              }
            }
          };

          pump().catch((err: unknown) => {
            fail(session, err instanceof Error ? err : new Error("AudioPlayer: streaming failure"));
          });
        });
      },
      [stop, teardown, fail],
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
