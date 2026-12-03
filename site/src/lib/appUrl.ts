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
