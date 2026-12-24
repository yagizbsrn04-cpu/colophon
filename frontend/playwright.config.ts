import { defineConfig } from "@playwright/test";
const web = (port: number, env: Record<string, string>) => ({ command: `npx next start -p ${port}`, port, env: { DESIGN_PREVIEW: "0", BACKEND_URL: "", ...env }, reuseExistingServer: false });
/** 3100: sample content. 3101: no server configured. 3102: the full product with the real API. 3103: the API is down. */
export default defineConfig({
  testDir: "e2e", fullyParallel: true, workers: 2, timeout: 90_000, reporter: [["list"]], use: { baseURL: "http://localhost:3100", launchOptions: { executablePath: process.env.CHROMIUM_PATH, env: { ...process.env, LANG: "C.UTF-8" } } },
  webServer: [
    { command: "bash e2e/backend.sh", url: "http://127.0.0.1:8100/readyz", timeout: 120_000, reuseExistingServer: false },
    web(3100, { DESIGN_PREVIEW: "1" }), web(3101, {}), web(3102, { BACKEND_URL: "http://127.0.0.1:8100" }), web(3103, { BACKEND_URL: "http://127.0.0.1:9" }),
  ],
});
