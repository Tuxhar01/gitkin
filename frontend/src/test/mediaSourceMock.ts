/**
 * mediaSourceMock.ts
 *
 * Asynchronous MediaSource / SourceBuffer mock for jsdom. It models the parts of
 * Media Source Extensions that matter for the SourceBuffer race:
 *
 *  - `appendBuffer` sets `updating = true` and completes later (on a controllable
 *    scheduler), then fires `update` and `updateend`.
 *  - `appendBuffer` throws `InvalidStateError` with Chrome's message while updating,
 *    and a "removed" error when the buffer's MediaSource is detached or closed.
 *  - `endOfStream` throws `InvalidStateError` while any buffer is updating or when
 *    `readyState` is not "open".
 *  - `readyState` goes closed -> open (on a later task, after the object URL is
 *    assigned to `audio.src`) -> ended. Clearing the element source detaches it.
 *  - `abort()` and an error-injection hook are supported.
 *  - Every operation is appended to `mediaLog` so tests can assert ordering.
 *
 * Usage: `const env = installMediaSourceMock({ mode: "manual" })` in a test, then
 * `env.flush()` to run one scheduled task or `env.flushAll()` to drain the queue.
 * Call `env.uninstall()` afterwards.
 */

import { vi } from "vitest";

export const CHROME_UPDATING_MESSAGE =
  "Failed to execute 'appendBuffer' on 'SourceBuffer': This SourceBuffer is still processing an 'appendBuffer' or 'remove' operation.";
export const CHROME_REMOVED_MESSAGE =
  "Failed to execute 'appendBuffer' on 'SourceBuffer': This SourceBuffer has been removed from the parent media source.";

type Listener = (ev: Event) => void;

class MiniTarget {
  private listeners = new Map<string, Array<{ fn: Listener; once: boolean }>>();

  addEventListener(type: string, fn: Listener, opts?: boolean | { once?: boolean }) {
    const once = typeof opts === "object" && !!opts.once;
    const arr = this.listeners.get(type) ?? [];
    if (arr.some((l) => l.fn === fn)) return;
    arr.push({ fn, once });
    this.listeners.set(type, arr);
  }

  removeEventListener(type: string, fn: Listener) {
    const arr = this.listeners.get(type);
    if (!arr) return;
    this.listeners.set(
      type,
      arr.filter((l) => l.fn !== fn),
    );
  }

  /** Number of listeners currently registered for `type` (used to detect leaks). */
  listenerCount(type: string): number {
    return this.listeners.get(type)?.length ?? 0;
  }

  protected emit(type: string) {
    const arr = [...(this.listeners.get(type) ?? [])];
    for (const l of arr) {
      if (l.once) this.removeEventListener(type, l.fn);
      l.fn(new Event(type));
    }
  }
}

function invalidState(message: string): DOMException {
  return new DOMException(message, "InvalidStateError");
}

export class MockSourceBuffer extends MiniTarget {
  updating = false;
  /** True once the parent MediaSource was detached or closed. */
  removed = false;
  readonly id: number;
  appended: ArrayBuffer[] = [];
  private inFlight: { cancelled: boolean } | null = null;
  readonly parent: MockMediaSource;
  private readonly env: MediaSourceMockEnv;

  constructor(parent: MockMediaSource, env: MediaSourceMockEnv) {
    super();
    this.parent = parent;
    this.env = env;
    this.id = ++env.counters.sb;
  }

  private name() {
    return `sb${this.id}`;
  }

  appendBuffer(data: ArrayBuffer | ArrayBufferView) {
    const bytes = data instanceof ArrayBuffer ? data.byteLength : data.byteLength;
    if (this.removed || this.parent.readyState === "closed") {
      this.env.mediaLog.push(`${this.name()}:appendBuffer(${bytes}) THROWS removed`);
      throw invalidState(CHROME_REMOVED_MESSAGE);
    }
    if (this.updating) {
      this.env.mediaLog.push(`${this.name()}:appendBuffer(${bytes}) THROWS updating`);
      throw invalidState(CHROME_UPDATING_MESSAGE);
    }
    this.env.appendCalls += 1;
    if (this.env.failAppendAt === this.env.appendCalls) {
      this.env.mediaLog.push(`${this.name()}:appendBuffer(${bytes}) THROWS injected`);
      throw this.env.failAppendWith();
    }
    if (this.parent.readyState === "ended") this.parent.reopen();
    this.env.mediaLog.push(`${this.name()}:appendBuffer(${bytes})`);
    this.updating = true;
    this.appended.push(data instanceof ArrayBuffer ? data : (data.buffer as ArrayBuffer));
    const op = { cancelled: false };
    this.inFlight = op;
    const finish = () => {
      if (op.cancelled) return;
      if (this.inFlight === op) this.inFlight = null;
      this.env.mediaLog.push(`${this.name()}:updateend`);
      this.emit("updateend");
    };
    this.env.schedule(() => {
      if (op.cancelled) return;
      this.updating = false;
      this.env.mediaLog.push(`${this.name()}:update`);
      this.emit("update");
      if (this.env.chromeLike) this.env.schedule(finish);
      else finish();
    });
  }

  /** Abort the in-flight operation, like SourceBuffer.abort(). Fires abort and updateend. */
  abort() {
    if (this.removed) {
      throw invalidState(
        "Failed to execute 'abort' on 'SourceBuffer': This SourceBuffer has been removed from the parent media source.",
      );
    }
    this.env.mediaLog.push(`${this.name()}:abort`);
    if (this.inFlight) {
      this.inFlight.cancelled = true;
      this.inFlight = null;
      this.updating = false;
      this.emit("abort");
      this.emit("updateend");
    }
  }

  /** Test hook: fail the in-flight append. Fires `error`, then `updateend`. */
  injectError() {
    if (this.inFlight) {
      this.inFlight.cancelled = true;
      this.inFlight = null;
    }
    this.updating = false;
    this.env.mediaLog.push(`${this.name()}:error`);
    this.emit("error");
    this.emit("updateend");
  }

  /** Called when the parent detaches. Pending completion events never fire. */
  markRemoved() {
    this.removed = true;
    if (this.inFlight) this.inFlight.cancelled = true;
    this.inFlight = null;
    this.updating = false;
  }
}

export class MockMediaSource extends MiniTarget {
  static isTypeSupported = (type: string) => type === "audio/mpeg";

  readyState: "closed" | "open" | "ended" = "closed";
  readonly id: number;
  sourceBuffers: MockSourceBuffer[] = [];
  attachedTo: HTMLMediaElement | null = null;
  private readonly env: MediaSourceMockEnv;

  constructor() {
    super();
    this.env = currentEnv();
    this.id = ++this.env.counters.ms;
    this.env.mediaSources.push(this);
  }

  private name() {
    return `ms${this.id}`;
  }

  /** Called by the mock when the object URL is assigned to `audio.src`. */
  attach(audio: HTMLMediaElement) {
    this.attachedTo = audio;
    this.env.schedule(() => {
      if (this.attachedTo !== audio || this.readyState !== "closed") return;
      this.readyState = "open";
      this.env.mediaLog.push(`${this.name()}:sourceopen`);
      this.emit("sourceopen");
    });
  }

  /** Called when the element drops its source (removeAttribute("src") + load()). */
  detach() {
    if (this.readyState === "closed" && !this.attachedTo) return;
    this.env.mediaLog.push(`${this.name()}:detach`);
    this.attachedTo = null;
    this.readyState = "closed";
    for (const sb of this.sourceBuffers) sb.markRemoved();
    this.sourceBuffers = [];
    this.emit("sourceclose");
  }

  /** Chrome reopens an ended MediaSource when more data is appended. */
  reopen() {
    this.readyState = "open";
    this.env.mediaLog.push(`${this.name()}:sourceopen(reopen)`);
    this.emit("sourceopen");
  }

  addSourceBuffer(type: string): MockSourceBuffer {
    if (this.readyState !== "open") {
      throw invalidState(
        "Failed to execute 'addSourceBuffer' on 'MediaSource': The MediaSource's readyState is not 'open'.",
      );
    }
    if (this.env.addSourceBufferThrows) {
      throw new DOMException("The MediaSource is out of memory.", "QuotaExceededError");
    }
    if (!MockMediaSource.isTypeSupported(type)) {
      throw new DOMException("The type provided is not supported.", "NotSupportedError");
    }
    const sb = new MockSourceBuffer(this, this.env);
    this.sourceBuffers.push(sb);
    this.env.mediaLog.push(`${this.name()}:addSourceBuffer -> sb${sb.id}`);
    return sb;
  }

  endOfStream() {
    if (this.readyState !== "open") {
      this.env.mediaLog.push(`${this.name()}:endOfStream THROWS not-open`);
      throw invalidState(
        "Failed to execute 'endOfStream' on 'MediaSource': The MediaSource's readyState is not 'open'.",
      );
    }
    if (this.sourceBuffers.some((sb) => sb.updating)) {
      this.env.mediaLog.push(`${this.name()}:endOfStream THROWS updating`);
      throw invalidState(
        "Failed to execute 'endOfStream' on 'MediaSource': The MediaSource's readyState is not 'open' or one or more SourceBuffers are still updating.",
      );
    }
    this.env.mediaLog.push(`${this.name()}:endOfStream`);
    this.readyState = "ended";
    this.emit("sourceended");
  }
}

export interface MediaSourceMockEnv {
  mode: "auto" | "manual";
  mediaLog: string[];
  mediaSources: MockMediaSource[];
  counters: { ms: number; sb: number };
  revokeCount: number;
  revoked: string[];
  created: string[];
  audioCalls: string[];
  /** Blobs passed to URL.createObjectURL (the Blob fallback). */
  blobs: Blob[];
  /** Number of appendBuffer calls that reached the mock (1-based index of the next is count+1). */
  appendCalls: number;
  /** Fault injection: throw this on the Nth appendBuffer call (1-based). */
  failAppendAt: number | null;
  failAppendWith: () => unknown;
  /** Fault injection: addSourceBuffer throws. */
  addSourceBufferThrows: boolean;
  /** Fault injection: audio.play() rejects with this value. */
  playRejectsWith: unknown;
  /** Chrome-like: `updating` clears (and `update` fires) one task before `updateend`. */
  chromeLike: boolean;
  /** Detaching the MediaSource on load() happens on a later task. */
  asyncDetach: boolean;
  /** All SourceBuffers created, in order. */
  sourceBuffers(): MockSourceBuffer[];
  schedule(task: () => void): void;
  /** Run the oldest scheduled task (manual mode). Returns false if none. */
  flush(): boolean;
  /** Run tasks until none remain, including ones scheduled meanwhile. */
  flushAll(): void;
  pending(): number;
  uninstall(): void;
}

let activeEnv: MediaSourceMockEnv | null = null;

function currentEnv(): MediaSourceMockEnv {
  if (!activeEnv) throw new Error("installMediaSourceMock() has not been called");
  return activeEnv;
}

/** Let promise continuations run (pump awaits) without running mock tasks. */
export async function microtasks(rounds = 20): Promise<void> {
  for (let i = 0; i < rounds; i += 1) await Promise.resolve();
}

export function installMediaSourceMock(opts: { mode?: "auto" | "manual"; chromeLike?: boolean; asyncDetach?: boolean } = {}): MediaSourceMockEnv {
  const queue: Array<() => void> = [];
  const urlMap = new Map<string, MockMediaSource>();
  let urlCounter = 0;

  const env: MediaSourceMockEnv = {
    mode: opts.mode ?? "manual",
    mediaLog: [],
    mediaSources: [],
    counters: { ms: 0, sb: 0 },
    revokeCount: 0,
    revoked: [],
    created: [],
    audioCalls: [],
    blobs: [],
    appendCalls: 0,
    failAppendAt: null,
    failAppendWith: () => invalidState(CHROME_UPDATING_MESSAGE),
    addSourceBufferThrows: false,
    playRejectsWith: undefined,
    chromeLike: opts.chromeLike ?? false,
    asyncDetach: opts.asyncDetach ?? false,
    sourceBuffers: () => env.mediaSources.flatMap((m) => m.sourceBuffers),
    schedule(task) {
      if (env.mode === "auto") setTimeout(task, 0);
      else queue.push(task);
    },
    flush() {
      const task = queue.shift();
      if (!task) return false;
      task();
      return true;
    },
    flushAll() {
      let guard = 0;
      while (queue.length && guard++ < 10_000) queue.shift()!();
    },
    pending: () => queue.length,
    uninstall() {
      for (const restore of restorers.reverse()) restore();
      activeEnv = null;
    },
  };
  const restorers: Array<() => void> = [];
  activeEnv = env;

  vi.stubGlobal("MediaSource", MockMediaSource);

  const origCreate = (URL as unknown as { createObjectURL?: unknown }).createObjectURL;
  const origRevoke = (URL as unknown as { revokeObjectURL?: unknown }).revokeObjectURL;
  (URL as unknown as Record<string, unknown>).createObjectURL = (obj: unknown) => {
    const url = `blob:mock/${++urlCounter}`;
    env.created.push(url);
    if (obj instanceof MockMediaSource) urlMap.set(url, obj);
    else if (obj instanceof Blob) env.blobs.push(obj);
    return url;
  };
  (URL as unknown as Record<string, unknown>).revokeObjectURL = (url: string) => {
    env.revokeCount += 1;
    env.revoked.push(url);
  };
  restorers.push(() => {
    (URL as unknown as Record<string, unknown>).createObjectURL = origCreate;
    (URL as unknown as Record<string, unknown>).revokeObjectURL = origRevoke;
  });

  // Intercept `audio.src = url` so the MediaSource attaches on a later task.
  const proto = HTMLMediaElement.prototype;
  const srcDesc = Object.getOwnPropertyDescriptor(proto, "src");
  const attached = new WeakMap<HTMLMediaElement, MockMediaSource>();
  Object.defineProperty(proto, "src", {
    configurable: true,
    get() {
      return srcDesc?.get?.call(this) ?? "";
    },
    set(value: string) {
      srcDesc?.set?.call(this, value);
      const ms = urlMap.get(value);
      if (ms) {
        attached.set(this, ms);
        ms.attach(this);
      }
    },
  });
  restorers.push(() => {
    if (srcDesc) Object.defineProperty(proto, "src", srcDesc);
  });

  const stubs: Array<[string, unknown]> = [
    [
      "play",
      function (this: HTMLMediaElement) {
        env.audioCalls.push("play");
        if (env.playRejectsWith !== undefined) return Promise.reject(env.playRejectsWith);
        Object.defineProperty(this, "paused", { configurable: true, value: false });
        return Promise.resolve();
      },
    ],
    [
      "pause",
      function (this: HTMLMediaElement) {
        env.audioCalls.push("pause");
        Object.defineProperty(this, "paused", { configurable: true, value: true });
      },
    ],
    [
      "load",
      function (this: HTMLMediaElement) {
        env.audioCalls.push("load");
        // A load() with no src attribute detaches whatever MediaSource was attached.
        if (!this.hasAttribute("src")) {
          const ms = attached.get(this);
          if (ms) {
            attached.delete(this);
            if (env.asyncDetach) env.schedule(() => ms.detach());
            else ms.detach();
          }
        }
      },
    ],
  ];
  for (const [name, fn] of stubs) {
    const orig = Object.getOwnPropertyDescriptor(proto, name);
    Object.defineProperty(proto, name, { configurable: true, writable: true, value: fn });
    restorers.push(() => {
      if (orig) Object.defineProperty(proto, name, orig);
    });
  }

  return env;
}

/** Build a ReadableStream whose chunks are pushed by the test. */
export function controlledStream(): {
  stream: ReadableStream<Uint8Array>;
  push(bytes?: number): void;
  close(): void;
  error(err?: unknown): void;
} {
  let ctrl!: ReadableStreamDefaultController<Uint8Array>;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      ctrl = c;
    },
  });
  return {
    stream,
    push: (bytes = 4) => ctrl.enqueue(new Uint8Array(bytes).fill(1)),
    close: () => ctrl.close(),
    error: (err = new Error("stream error")) => ctrl.error(err),
  };
}
