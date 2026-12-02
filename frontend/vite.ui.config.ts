import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Serves the REAL app (index.html -> src/main.tsx) for the Playwright screenshot
// harness. No /api proxy: every /api/* request is mocked with page.route.
export default defineConfig({
  plugins: [react()],
  server: { port: 4180, strictPort: true },
});
