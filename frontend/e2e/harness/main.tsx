import { createRef } from "react";
import { createRoot } from "react-dom/client";
import AudioPlayer, { type AudioPlayerHandle } from "../../src/components/AudioPlayer";

interface Rec {
  events: string[];
  errors: string[];
  paths: string[];
  endedAt: number[];
}
const rec: Rec = { events: [], errors: [], paths: [], endedAt: [] };
(window as unknown as { rec: Rec }).rec = rec;

// Record which path was used: a MediaSource object URL, or a Blob URL.
const origCreate = URL.createObjectURL.bind(URL);
URL.createObjectURL = (obj: Blob | MediaSource) => {
  rec.paths.push(typeof MediaSource !== "undefined" && obj instanceof MediaSource ? "mse" : "blob");
  return origCreate(obj);
};

const ref = createRef<AudioPlayerHandle>();
const w = window as unknown as Record<string, unknown>;

createRoot(document.getElementById("root")!).render(
  <AudioPlayer
    ref={ref}
    onError={(e) => rec.errors.push(e.message)}
  />,
);

const audio = () => document.querySelector("audio") as HTMLAudioElement;
let wired = false;
function wire() {
  if (wired) return;
  const a = audio();
  if (!a) return;
  wired = true;
  a.addEventListener("ended", () => rec.endedAt.push(a.currentTime));
  for (const n of ["playing", "ended", "error"]) a.addEventListener(n, () => rec.events.push(n));
}

async function body(url: string) {
  const res = await fetch(url);
  return res.body as ReadableStream<Uint8Array>;
}

w.playUrl = async (url: string) => {
  wire();
  const p = ref.current!.play(await body(url));
  return p.then(() => "resolved", (e: Error) => "rejected:" + e.message);
};

/** Re-chunk the file into small pieces delivered with delays. */
w.playChunked = async (url: string, size: number, delayMs: number) => {
  wire();
  const bytes = new Uint8Array(await (await fetch(url)).arrayBuffer());
  let off = 0;
  const stream = new ReadableStream<Uint8Array>({
    async pull(c) {
      if (off >= bytes.length) return c.close();
      c.enqueue(bytes.slice(off, off + size));
      off += size;
      await new Promise((r) => setTimeout(r, delayMs));
    },
  });
  return ref.current!.play(stream).then(() => "resolved", (e: Error) => "rejected:" + e.message);
};

w.stop = () => ref.current!.stop();
w.currentTime = () => audio()?.currentTime ?? 0;
w.ready = true;
