import { voiceStateAt } from "../lib/voiceStates.ts";
import { q, type SceneCtx } from "./types.ts";

/**
 * Chapter 03: the decorative voice illustration steps through ready, listening, investigating and
 * speaking as it crosses the viewport. It is scroll-driven only. No audio, no microphone, and the
 * whole element is aria-hidden in the markup.
 */
export function voiceScene(c: SceneCtx): void {
  const wrap = c.doc.getElementById("voice-visual");
  const vv = wrap && q(wrap, ".vv");
  if (!wrap || !vv) return;
  const set = (state: string): void => {
    if (vv.dataset.state !== state) vv.dataset.state = state;
  };
  c.ST.create({
    trigger: wrap,
    start: "top 82%",
    end: "bottom 30%",
    onUpdate: (self) => set(voiceStateAt(self.progress)),
    onRefresh: (self) => set(voiceStateAt(self.progress)),
  });
}
