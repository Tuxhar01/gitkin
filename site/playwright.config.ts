import { defineConfig } from "@playwright/test";

// Port 4300 so the suite never touches the app's 5173 or 8000 servers.
export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 60_000,
  workers: 1,
  reporter: "list",
  outputDir: "test-results",
  use: {
    baseURL: "http://localhost:4300",
    colorScheme: "dark",
    launchOptions: { args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  webServer: {
    command: "npm run build && npm run preview -- --strictPort",
    url: "http://localhost:4300/",
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
