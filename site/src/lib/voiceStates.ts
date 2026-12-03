/** Voice companion illustration states. Purely decorative: no audio, no microphone. */
export const VOICE_STATES = ["ready", "listening", "investigating", "speaking"] as const;
export type VoiceState = (typeof VOICE_STATES)[number];

/** State for scroll progress 0..1 through the illustration: four equal slices. */
export function voiceStateAt(progress: number): VoiceState {
  if (!Number.isFinite(progress)) return "ready";
  const p = Math.min(1, Math.max(0, progress));
  return VOICE_STATES[Math.min(VOICE_STATES.length - 1, Math.floor(p * VOICE_STATES.length))];
}
