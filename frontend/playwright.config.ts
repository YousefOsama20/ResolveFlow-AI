import { defineConfig } from "@playwright/test";

const port = 3217;
const apiPort = 3218;

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL ?? "chrome",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: `node tests/fixture-api.mjs ${apiPort}`,
      url: `http://127.0.0.1:${apiPort}/health`,
    },
    {
      command: `node node_modules/next/dist/bin/next dev --hostname 127.0.0.1 --port ${port}`,
      url: `http://127.0.0.1:${port}`,
      env: { RESOLVEFLOW_API_URL: `http://127.0.0.1:${apiPort}` },
      timeout: 120_000,
    },
  ],
});
