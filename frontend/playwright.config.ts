import { defineConfig } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
const externalServer = process.env.METER_E2E_URL;
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 15000,
  use: {
    channel: process.env.CI ? undefined : "chrome",
    screenshot: "only-on-failure",
    baseURL: externalServer ?? "http://127.0.0.1:18791",
  },
  webServer: externalServer
    ? undefined
    : {
        command:
          (process.env.CI ? "python" : "../.venv/bin/python") +
          " ../tests/e2e_server.py",
        url: "http://127.0.0.1:18791/health",
        env: {
          METER_DATA_DIR: mkdtempSync(join(tmpdir(), "meter-e2e-")),
          METER_API_TOKEN: "test-only-workspace",
          METER_HA_ADDON: "0",
          METER_CAMERA_NETWORKS: "",
        },
      },
});
