import { defineConfig } from "@playwright/test";

// Maintainer-run gallery capture against the LIVE sites (see GALLERY.md). No local web server is started.
// The default suite never runs this: playwright.config.ts only matches *.spec.ts.
export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: /gallery\.capture\.ts$/,
  timeout: 900_000,
  workers: 1,
  reporter: "list",
  outputDir: "test-results/gallery",
  use: {
    colorScheme: "dark",
    trace: "off",
    video: "off",
    screenshot: "off",
    launchOptions: { args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--autoplay-policy=no-user-gesture-required"] },
  },
});
