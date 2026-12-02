import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dedicated config for the Playwright audio harness (not used by the app build).
export default defineConfig({
  root: "e2e",
  plugins: [react()],
  server: { port: 4179, strictPort: true, fs: { allow: [".."] } },
});
