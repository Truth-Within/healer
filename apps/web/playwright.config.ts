import { defineConfig } from "@playwright/test";

// Runs against a live web app (pnpm start) proxying to a backend seeded with synthetic demo data
// (python -m app.cli seed-demo, HEALER_DEMO_PASSWORD set to E2E_PASSWORD).
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  retries: 0,
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "off",
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
});
