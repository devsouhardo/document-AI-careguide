import { defineConfig, devices } from "@playwright/test";

/** Browser tests against the full local system. `make e2e` builds the site and runs them. */
export default defineConfig({
  testDir: "e2e",
  // Those check the real site, see docs/deploy.md, and the 1,000-page file, see evals/large.
  testIgnore: ["live/**", "large/**"],
  outputDir: "e2e/results",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  // A test that only passes the second time is broken.
  retries: 0,
  workers: process.env.CI ? 2 : 4,
  timeout: 60_000,
  expect: { timeout: 20_000 },
  reporter: process.env.CI
    ? [["github"], ["list"], ["html", { outputFolder: "e2e/report", open: "never" }]]
    : [["list"]],
  use: {
    baseURL: "http://localhost:3100",
    // What moves could be measured or looked at halfway.
    contextOptions: { reducedMotion: "reduce" },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: "uv run python -m scripts.e2e_api",
      cwd: "../api",
      env: { PYTHONPATH: ".:.." },
      url: "http://localhost:8100/health",
      stdout: "pipe",
    },
    {
      // Serves the files with the same rules as the live site.
      command: "pnpm exec wrangler dev --port 3100 --assets .next-e2e",
      url: "http://localhost:3100",
      env: { WRANGLER_SEND_METRICS: "false" },
    },
  ],
});
