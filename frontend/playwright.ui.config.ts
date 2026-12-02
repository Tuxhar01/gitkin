import { defineConfig } from "@playwright/test";

// Screenshot harness for the real app. Separate from the audio e2e config
// (playwright.config.ts) and from vitest. Run with `npm run test:ui`.
export default defineConfig({
  testDir: "./e2e/ui",
  testMatch: /.*\.capture\.ts/,
  timeout: 90_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://localhost:4180",
    reducedMotion: "reduce",
    colorScheme: "dark",
    launchOptions: { args: ["--autoplay-policy=no-user-gesture-required"] },
  },
  webServer: {
    command: "npx vite --config vite.ui.config.ts",
    url: "http://localhost:4180/",
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
