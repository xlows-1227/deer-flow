import { defineConfig, devices } from "@playwright/test";

/**
 * Throwaway config for a local verification run.
 *
 * It reuses the production build in `.next` and starts the app itself with
 * the same throwaway environment the repository config uses for the e2e
 * suite.  Deleted after the verification run.
 */
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  retries: 0,
  workers: 1,
  reporter: "list",
  timeout: 60_000,

  use: {
    baseURL: "http://localhost:3000",
    trace: "off",
  },

  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],

  webServer: {
    command: "pnpm start",
    url: "http://localhost:3000",
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      SKIP_ENV_VALIDATION: "1",
      DEER_FLOW_AUTH_DISABLED: "1",
    },
  },
});
