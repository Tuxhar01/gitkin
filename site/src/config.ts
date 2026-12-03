import { resolveAppUrl } from "./lib/appUrl";

export { resolveAppUrl, DEFAULT_APP_URL } from "./lib/appUrl";

export const GITHUB_URL = "https://github.com/Tuxhar01/gitkin";

/** The App_URL for this build, from VITE_APP_URL with the documented default. */
export const APP_URL: string = resolveAppUrl(import.meta.env.VITE_APP_URL);
