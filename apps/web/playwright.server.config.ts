import { defineConfig, devices } from "@playwright/test";

/** Menguji klinik.html terhadap server dan PostgreSQL sungguhan. Jalankan `npm run build` dulu. */
export default defineConfig({
  testDir: "e2e-server",
  workers: 1,
  use: { ...devices["Desktop Chrome"], actionTimeout: 8_000, baseURL: "http://127.0.0.1:8010/static/app/klinik.html", trace: "retain-on-failure" },
  webServer: { command: `${process.env.PYTHON ?? "python"} e2e-server/server.py`, url: "http://127.0.0.1:8010/api/v1/health", timeout: 60_000, reuseExistingServer: false },
});
