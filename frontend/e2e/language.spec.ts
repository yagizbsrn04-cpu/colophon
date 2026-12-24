import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { LOCALES } from "../lib/locales";
import { FULL, owner, PAGES, prefer, SETTINGS, visitor } from "./helpers";

type Tree = { [k: string]: string | Tree };
const texts = (t: Tree): string[] => Object.values(t).flatMap((v) => (typeof v === "string" ? [v] : texts(v)));
const load = (path: string) => texts(JSON.parse(readFileSync(path, "utf8")) as Tree);
const all = (l: string) => [...load(`messages/${l}.json`), ...load(`samples/text/${l}.json`)];
const OTHER_SCRIPT = ["ru", "zh", "ar", "hi", "bg", "uk", "ja"];

type Seen = { text: string[]; scroll: number };
const look = (page: Page, locale: string): Promise<Seen> => page.evaluate((l) => {
  const text: string[] = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) { const e = walk.currentNode.parentElement, s = walk.currentNode.textContent?.trim(); if (e && s && e.closest("[lang]")?.getAttribute("lang") === l && !e.closest("script, style, code, kbd, bdi")) text.push(s); }
  for (const e of document.querySelectorAll("[aria-label], [placeholder]")) for (const a of ["aria-label", "placeholder"]) { const v = e.getAttribute(a); if (v && !/\.(pdf|docx|xlsx)/.test(v)) text.push(v); }
  return { text, scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
}, locale);
/** Text outside file names, code and passages marked as another language must be in the chosen language. */
function expectTranslated(seen: string[], locale: string, where: string) {
  const own = new Set(all(locale)), english = new Set(all("en").filter((s) => !own.has(s)));
  expect(seen.length, where).toBeGreaterThan(5);
  expect.soft(seen.filter((s) => english.has(s)), `${where}: English text`).toEqual([]);
  if (OTHER_SCRIPT.includes(locale)) expect.soft(seen.filter((s) => /[A-Za-z]{2,}(\s+[a-z]{2,}){2,}/.test(s)), `${where}: three Latin words in a row`).toEqual([]);
}
for (const locale of LOCALES.filter((l) => l !== "en")) test(`language: ${locale} leaves no English behind`, async ({ page, context }) => {
  await prefer(context, { locale });
  for (const path of [...PAGES, "/evaluation", "/integrations", "/settings"]) { await page.goto(path); expectTranslated((await look(page, locale)).text, locale, path); }
});
for (const locale of LOCALES) test(`account pages: ${locale} is complete and fits every width`, async ({ browser }) => {
  const { page, post } = await owner(browser, { locale }), out = await visitor(browser, { locale });
  await post("/teams", { name: "Legal" }); await post("/invitations", { email: "someone.with.a.long.address@subdomain.example.test", role: "admin" }); await post("/api-keys", { name: "Script", access: "write" });
  for (const width of [360, 820, 1440]) for (const [p, path] of [[out, "/sign-up"], ...SETTINGS.map((s) => [page, s] as const)] as const) {
    await p.setViewportSize({ width, height: 900 }); await p.goto(path, { waitUntil: "networkidle" });
    const seen = await look(p, locale); expect.soft(seen.scroll, `${path} at ${width}`).toBe(0); if (locale !== "en") expectTranslated(seen.text, locale, path);
  }
});
for (const locale of LOCALES) test(`documents: ${locale} is complete and fits every width`, async ({ browser }) => {
  const { page, post, org } = await owner(browser, { locale }); await page.goto("/knowledge", { waitUntil: "networkidle" }); if (locale !== "en") expectTranslated((await look(page, locale)).text, locale, "empty");
  const kb = ((await (await post("/knowledge-bases", { name: "KB-1", everyone: true })).json()) as { id: string }).id; await post(`/knowledge-bases/${kb}/folders`, { name: "F-1" });
  const add = async (name: string, body: string) => (await (await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": encodeURIComponent(name) }, data: Buffer.from(body) })).json()) as { id: string };
  const good = await add("A long document name that needs more than one line.txt", "Paragraph 1."); await add("empty.txt", " \n \n ");
  await page.goto("/knowledge"); await expect(page.locator(".text-supported").filter({ visible: true }).first()).toBeVisible({ timeout: 40_000 });
  for (const width of [360, 820, 1440]) for (const path of ["/knowledge", `/knowledge/${good.id}`, "/search", "/search?q=paragraph", "/search?q=qqqq"]) {
    await page.setViewportSize({ width, height: 900 }); await page.goto(path, { waitUntil: "networkidle" });
    const seen = await look(page, locale); expect.soft(seen.scroll, `${path} at ${width}`).toBe(0); if (locale !== "en") expectTranslated(seen.text.filter((s) => !/KB-1|F-1|A long|Paragraph/.test(s)), locale, path);
  }
});
for (const locale of LOCALES) test(`workspace: ${locale} is complete and fits every width`, async ({ browser }) => {
  const { page, post, org } = await owner(browser, { locale }), kb = ((await (await post("/knowledge-bases", { name: "KB-1", everyone: true })).json()) as { id: string }).id; await post("/knowledge-bases", { name: "KB-2", everyone: true });
  await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": "KB-doc.txt" }, data: Buffer.from("Paragraph termination seven.") });
  await expect.poll(async () => ((await (await post("/search", { query: "paragraph" })).json()) as { results: unknown[] }).results.length, { timeout: 40_000 }).toBe(1);
  const check = async (what: string) => { for (const width of [360, 820, 1440]) { await page.setViewportSize({ width, height: 900 }); await page.waitForTimeout(150); const seen = await look(page, locale); expect.soft(seen.scroll, `${what} at ${width}`).toBe(0); if (locale !== "en") expectTranslated(seen.text.filter((x) => !/KB-|Paragraph|99|Qwen/.test(x)), locale, what); } };
  await page.goto("/workspace", { waitUntil: "networkidle" }); await check("empty");
  const box = page.locator("form textarea"); await box.fill("KB-paragraph"); await box.press("Enter"); await expect(page.locator(".claim")).toHaveCount(2, { timeout: 20_000 }); await box.fill("KB-paragraph unanswerable"); await box.press("Enter"); await expect(page.locator("article")).toHaveCount(2); await expect(page.locator("article a")).toBeVisible({ timeout: 20_000 }); await check("answers");
});
test("a document keeps its own reading direction", async ({ browser }) => {
  for (const [locale, text, dir] of [["ar", "Bu sözleşme 30 gün sonra biter.", "ltr"], ["tr", "ينتهي هذا العقد بعد 30 يومًا.", "rtl"]] as const) {
    const { page, post, org } = await owner(browser, { locale }), kb = ((await (await post("/knowledge-bases", { name: "K", everyone: true })).json()) as { id: string }).id;
    const { id } = (await (await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": "x.txt" }, data: Buffer.from(text) })).json()) as { id: string };
    await page.goto(`/knowledge/${id}`); await expect(page.getByText(text)).toHaveCSS("direction", dir, { timeout: 40_000 });
  }
});
test("the design page changes the whole app and can be reset", async ({ page, context }) => {
  await prefer(context, { locale: "tr", theme: "dark" }); await page.goto("/design", { waitUntil: "networkidle" });
  await page.getByRole("radio", { name: "Mavi" }).click(); await expect(page.locator("html")).toHaveAttribute("data-accent", "blue");
  await page.getByRole("radio", { name: "Yuvarlak" }).click(); await expect(page.locator("html")).toHaveAttribute("data-corners", "round");
  await page.goto("/knowledge"); const upload = page.getByRole("button", { name: "Dosya yükle" });
  await expect(upload).toHaveCSS("background-color", "rgb(47, 111, 208)"); await expect(upload).toHaveCSS("border-radius", "10px");
  await page.goto("/design", { waitUntil: "networkidle" }); await page.getByRole("button", { name: "Varsayılana dön" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-accent", "violet"); await expect(page.locator("html")).toHaveAttribute("data-corners", "soft");
});
test("the landing page opens the app in preview mode only", async ({ page, context }) => {
  await prefer(context, { locale: "tr" }); await page.goto("/"); await page.getByRole("link", { name: "Önizlemeyi aç" }).click(); await expect(page).toHaveURL(/workspace/);
  await page.goto("http://localhost:3101/"); await expect(page.getByRole("link", { name: "Önizlemeyi aç" })).toHaveCount(0);
});
