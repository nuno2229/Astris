import { defineConfig, devices } from "@playwright/test";

/** Layout tests (v0.3.0): every main screen on phones, a tablet and a laptop. Needs a running Astris at
 *  ASTRIS_URL (default http://localhost:8000) with sign-ups open; see e2e/README in the test file header. */
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: process.env.ASTRIS_URL ?? "http://localhost:8000", trace: "off" },
  globalSetup: "./e2e/setup.ts",
  projects: [
    { name: "iphone-se", use: { ...devices["iPhone SE"], browserName: "chromium" } },
    { name: "iphone-13", use: { ...devices["iPhone 13"], browserName: "chromium" } },
    { name: "pixel-7", use: { ...devices["Pixel 7"], browserName: "chromium" } },
    { name: "ipad", use: { ...devices["iPad (gen 7)"], browserName: "chromium" } },
    { name: "laptop", use: { viewport: { width: 1440, height: 900 } } },
    { name: "wide", use: { viewport: { width: 1920, height: 1080 } } },
  ],
});
