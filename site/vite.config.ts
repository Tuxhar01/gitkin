import { defineConfig, loadEnv, type Plugin } from "vite";
import { resolveAppUrl, shouldShowLocalNote } from "./src/lib/appUrl";

/** Bakes App_URL and the hosted/local note into the static HTML so it is right without JavaScript. */
function staticLaunchTarget(env: Record<string, string>): Plugin {
  const url = resolveAppUrl(env.VITE_APP_URL);
  const hosted = !shouldShowLocalNote(env.VITE_APP_HOSTED);
  return {
    name: "gitkin-static-launch-target",
    transformIndexHtml(html) {
      let out = html.replaceAll('data-app-link href="http://localhost:5173"', `data-app-link href="${url}"`);
      out = out.replaceAll("<code data-app-url-text>http://localhost:5173</code>", `<code data-app-url-text>${url}</code>`);
      if (hosted) {
        out = out.replaceAll("<p class=\"launch-note\" data-local-note>", "<p class=\"launch-note\" data-local-note hidden>");
        out = out.replaceAll("<p class=\"launch-note\" data-hosted-note hidden>", "<p class=\"launch-note\" data-hosted-note>");
      }
      return out;
    },
  };
}

// Relative base by default so dist/ works at a domain root, a GitHub Pages
// project subpath, Netlify and Vercel. Override with VITE_BASE.
export default defineConfig(({ mode }) => ({
  plugins: [staticLaunchTarget({ ...loadEnv(mode, process.cwd(), "VITE_"), ...(process.env as Record<string, string>) })],
  base: process.env.VITE_BASE || "./",
  build: { target: "es2022", sourcemap: false, chunkSizeWarningLimit: 700 },
  server: { port: 4300 },
  preview: { port: 4300 },
  define: { __MODE__: JSON.stringify(mode) },
}));
