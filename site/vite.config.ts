import { defineConfig } from "vite";

// Relative base by default so dist/ works at a domain root, a GitHub Pages
// project subpath, Netlify and Vercel. Override with VITE_BASE.
export default defineConfig(({ mode }) => ({
  base: process.env.VITE_BASE || "./",
  build: { target: "es2022", sourcemap: false, chunkSizeWarningLimit: 700 },
  server: { port: 4300 },
  preview: { port: 4300 },
  define: { __MODE__: JSON.stringify(mode) },
}));
