/** Opens the built demo the way GitHub Pages serves it and walks through it. Usage: node demo/check.mjs */
import { createServer } from "node:http";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test";
const site = path.join(import.meta.dirname, "site"), base = (process.env.DEMO_BASE ?? "/colophon").replace(/\/$/, ""), types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".txt": "text/plain", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".json": "application/json" };
const server = createServer((q, r) => {
  const url = decodeURIComponent(new URL(q.url, "http://x").pathname); let f = url.startsWith(base + "/") ? path.join(site, url.slice(base.length)) : "";
  if (f && existsSync(f) && statSync(f).isDirectory()) f = path.join(f, "index.html");
  const ok = f && existsSync(f); r.writeHead(ok ? 200 : 404, { "content-type": ok ? types[path.extname(f)] ?? "application/octet-stream" : "text/html" }).end(readFileSync(ok ? f : path.join(site, "404.html")));
}).listen(0), at = `http://localhost:${server.address().port}${base}`, faults = [];
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH }), locales = readdirSync(site).filter((d) => existsSync(path.join(site, d, "home")));
const must = (ok, what) => { if (!ok) faults.push(what); };
for (const locale of locales) {
  const page = await (await browser.newContext({ locale })).newPage();
  page.on("pageerror", (e) => faults.push(`${locale}: ${e.message}`)); page.on("console", (m) => { if (m.type() === "error" && !m.location().url.endsWith("/favicon.ico")) faults.push(`${locale}: ${m.text()}`); });
  page.on("response", (r) => { if (r.status() >= 400) faults.push(`${locale}: ${r.status()} ${r.url()}`); });
  await page.goto(at + "/"); await page.waitForURL(`${at}/${locale}/`);
  must((await page.locator("html").getAttribute("lang")) === locale, `${locale}: wrong language`);
  await page.locator(`main a[href="${base}/${locale}/workspace/"]`).click(); await page.waitForURL(`${at}/${locale}/workspace/`);
  for (const to of ["home", "knowledge", "research", "search", "evaluation", "integrations", "settings"]) {
    await page.locator(`nav a[href="${base}/${locale}/${to}/"]`).first().click(); await page.waitForURL(`${at}/${locale}/${to}/`); await page.locator("h1").first().waitFor();
  }
  must((await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0, `${locale}: page is too wide`);
  await page.context().close();
}
// The language and the theme can be changed, and both are kept.
const page = await (await browser.newContext({ locale: "tr" })).newPage(), t = JSON.parse(readFileSync(path.join(import.meta.dirname, "../messages/tr.json"), "utf8")).prefs;
await page.goto(`${at}/tr/home/`); await page.getByRole("button", { name: t.theme }).click(); await page.getByRole("menuitemradio", { name: t.dark }).click();
if (locales.includes("de")) { await page.getByRole("button", { name: t.language }).click(); await page.getByRole("menuitemradio", { name: "Deutsch" }).click(); await page.waitForURL(`${at}/de/home/`); await page.goto(at + "/"); await page.waitForURL(`${at}/de/`); }
must((await page.locator("html").getAttribute("data-theme")) === "dark", "theme was not kept");
if (process.env.PICTURES) for (const [n, u] of [["landing", "tr/"], ["workspace", "tr/workspace/"], ["home", "tr/home/"], ["research", "tr/research/"]]) { await page.goto(`${at}/${u}`); await page.waitForTimeout(400); await page.screenshot({ path: `${process.env.PICTURES}/${n}.png` }); }
await browser.close(); server.close();
console.log(faults.length ? [...new Set(faults)].join("\n") : `demo works in ${locales.length} languages`); process.exit(faults.length ? 1 : 0);
