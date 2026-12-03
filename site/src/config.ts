import { resolveAppUrl, shouldShowLocalNote } from "./lib/appUrl";

export { resolveAppUrl, shouldShowLocalNote, DEFAULT_APP_URL } from "./lib/appUrl";

export const GITHUB_URL = "https://github.com/Tuxhar01/gitkin";

/** The App_URL for this build, from VITE_APP_URL with the documented default. */
export const APP_URL: string = resolveAppUrl(import.meta.env.VITE_APP_URL);

/** True unless VITE_APP_HOSTED=true: whether to show the local-install note near Launch. */
export const SHOW_LOCAL_NOTE: boolean = shouldShowLocalNote(import.meta.env.VITE_APP_HOSTED);
