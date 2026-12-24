import { defineConfig, devices } from "@playwright/test";

/** Opens the 1,000-page file. `make large` starts it, see evals/large/README.md. */
export default defineConfig({
  testDir: ".",
  outputDir: "../results-large",
  timeout: 5 * 60_000,
  // Slow is a result here, not a failure.
  expect: { timeout: 60_000 },
  reporter: [["list"]],
  use: { ...devices["Desktop Chrome"], baseURL: "http://localhost:3100" },
  webServer: {
    command: "pnpm exec wrangler dev --port 3100 --assets .next-e2e",
    cwd: "../..",
    url: "http://localhost:3100",
    env: { WRANGLER_SEND_METRICS: "false" },
  },
});
