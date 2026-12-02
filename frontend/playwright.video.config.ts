import { defineConfig } from "@playwright/test";

// Optional motion recording (task 86). Not part of `npm run test:ui`.
// Run: npx playwright test -c playwright.video.config.ts
// The video is saved under e2e/screenshots/motion/, which is git-ignored.
export default defineConfig({
  testDir: "./e2e/ui",
  testMatch: /.*\.video\.ts/,
  timeout: 120_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://localhost:4180",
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
