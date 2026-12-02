/**
 * prefs.ts
 *
 * Small UI preferences kept in localStorage. Every access is guarded, so a browser that
 * blocks storage just runs with the defaults. Nothing here is sent anywhere.
 *
 * Requirement 79.1
 */

export const VOICE_REPLIES_KEY = "gitkin.prefs.voiceReplies";

/** Voice replies are on unless the stored value is exactly "false". Corrupt values mean on. */
export function parseVoiceReplies(raw: string | null | undefined): boolean {
  return raw !== "false";
}

/** The saved preference, defaulting to true (also when storage throws or holds junk). */
export function loadVoiceReplies(): boolean {
  try {
    return parseVoiceReplies(window.localStorage.getItem(VOICE_REPLIES_KEY));
  } catch {
    return true;
  }
}

/** Persist the preference; a blocked or full store is ignored. */
export function saveVoiceReplies(on: boolean): void {
  try {
    window.localStorage.setItem(VOICE_REPLIES_KEY, on ? "true" : "false");
  } catch {
    // Storage unavailable: the choice still applies for this session.
  }
}
