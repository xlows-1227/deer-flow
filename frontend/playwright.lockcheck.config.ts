import { defineConfig, devices } from "@playwright/test";

/**
 * Dedicated config for verifying the settings-dialog body-lock fix on an
 * isolated port. It reuses the existing e2e specs/fixtures but serves the
 * app on :3001 (pointing at the shared :8010 gateway) so the running
 * :3000/:8010 instances are untouched.
 */
export default defineConfig({
  testDir: "./tests/lockcheck",
  testMatch: /settings-dialog-body-lock\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  timeout: 180_000,
  expect: { timeout: 30_000 },
  use: {
    baseURL: "http://localhost:3001",
    trace: "off",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: {
    command: "pnpm exec next dev --webpack -p 3001",
    url: "http://localhost:3001/workspace/chats/new",
    reuseExistingServer: true,
    timeout: 180_000,
    env: {
      SKIP_ENV_VALIDATION: "1",
      DEER_FLOW_AUTH_DISABLED: "1",
      DEER_FLOW_INTERNAL_GATEWAY_BASE_URL: "http://localhost:8010",
      DEER_FLOW_TRUSTED_ORIGINS: "http://localhost:3000,http://localhost:3001",
      // Use an isolated build dir so this dev server doesn't collide with the
      // one already running on :3000 (same project directory).
      NEXT_DIST_DIR: ".next-3001",
    },
  },
});
