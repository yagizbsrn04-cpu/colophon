/** Starts the built app with sample content, reachable from this computer only. Works the same on Windows, macOS and Linux. */
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
const next = createRequire(import.meta.url).resolve("next/dist/bin/next");
spawn(process.execPath, [next, "start", "-H", "localhost", "-p", process.env.PORT ?? "3000"], { stdio: "inherit", env: { ...process.env, DESIGN_PREVIEW: "1" } }).on("exit", (code) => process.exit(code ?? 0));
