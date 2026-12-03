export const DEFAULT_APP_URL = "http://localhost:5173";

/** Returns the trimmed value when it is a valid http(s) URL, else the default. */
export function resolveAppUrl(env: string | undefined): string {
  if (typeof env !== "string") return DEFAULT_APP_URL;
  const value = env.trim();
  if (!value) return DEFAULT_APP_URL;
  try {
    const u = new URL(value);
    if ((u.protocol === "http:" || u.protocol === "https:") && u.hostname) return value;
  } catch {
    /* invalid */
  }
  return DEFAULT_APP_URL;
}

/**
 * Whether to show the "Launch opens a locally running GitKin" note. It is shown unless the build
 * sets VITE_APP_HOSTED to "true" (or "1"), meaning Launch points at a hosted app.
 */
export function shouldShowLocalNote(hosted: string | undefined): boolean {
  if (typeof hosted !== "string") return true;
  const v = hosted.trim().toLowerCase();
  return !(v === "true" || v === "1");
}
