import { defineConfig, devices } from "@playwright/test";

/** Checks the real site after a deployment. docs/deploy.md explains it. */
export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  outputDir: "../results-live",
  retries: 0,
  // Starting a worker on Cloud Run can take a minute, and one try of the AI up to two.
  timeout: 6 * 60_000,
  expect: { timeout: 30_000 },
  reporter: process.env.CI ? [["github"], ["list"]] : [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    // Without these, a step that never works would use up the whole time.
    actionTimeout: 30_000,
    navigationTimeout: 30_000,
    baseURL: process.env.SITE_ORIGIN ?? "https://careguide.snuggycat.workers.dev",
  },
});
