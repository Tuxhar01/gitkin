import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

// Manual screenshot capture only. Port 4300, server started and stopped by Playwright.
export default defineConfig({
  ...base,
  testDir: "./tests/e2e",
  testMatch: /capture\.(shots|p16|cta)\.ts$/,
});
