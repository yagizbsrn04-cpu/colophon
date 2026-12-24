import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser } from "@playwright/test";
import { FULL, owner, visitor } from "./helpers";

async function library(browser: Browser, cookies: Record<string, string> = {}) {
  const made = await owner(browser, cookies), { page, org, post } = made, base = async (name: string) => ((await (await post("/knowledge-bases", { name, everyone: true })).json()) as { id: string }).id;
  const add = async (kb: string, name: string, text: string) => ((await (await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": encodeURIComponent(name) }, data: Buffer.from(text) })).json()) as { id: string }).id;
  const first = await base("Contracts"), second = await base("People");
  await add(first, "Lease.txt", `${Array.from({ length: 14 }, (_, i) => `Clause ${i}. ${"This clause describes the rooms and the garden of the house in detail. ".repeat(9)}`).join("\n\n")}\n\nThe tenant may end the lease in writing 👍 three months before the end of a year.`);
  await add(first, "Mietvertrag.txt", "Der Mieter kann den Vertrag mit einer Frist von drei Monaten kündigen."); await add(second, "Leave.txt", "Every employee has twenty days of holiday.");
  await expect.poll(async () => ((await (await post("/search", { query: "lease" })).json()) as { waiting: number; results: unknown[] }).results.length ? ((await (await post("/search", { query: "lease" })).json()) as { waiting: number }).waiting : 9, { timeout: 60_000 }).toBe(0);
  return made;
}
test("search, open the passage, come back", async ({ browser }) => {
  const { page } = await library(browser); await page.goto("/home"); await page.getByRole("link", { name: "Search", exact: true }).click(); await expect(page.getByText("Ask in your own language")).toBeVisible();
  await page.getByRole("searchbox").fill("tenants months"); await page.keyboard.press("Enter");
  const top = page.getByRole("listitem").filter({ hasText: "Lease.txt" }).first(); await expect(top.locator("mark").first()).toHaveText("tenant"); await expect(top.locator("mark").nth(1)).toHaveText("months"); await expect(top).toContainText("Same words");
  await top.getByRole("link").click(); await expect(page).toHaveURL(/knowledge\/.*\?p=\d+/); const passage = page.locator("[data-found]"); await expect(passage).toContainText("three months before"); await expect(passage).toBeInViewport();
  await page.getByRole("link", { name: "Show from the beginning" }).click(); await expect(page.getByText("Clause 0.")).toBeVisible();
  await page.goBack(); await page.goBack(); await expect(page.getByRole("searchbox")).toHaveValue("tenants months"); await expect(page.locator("mark").first()).toBeVisible();
});
test("another language, a filter, and nothing found", async ({ browser }) => {
  const { page } = await library(browser, { locale: "tr" }); await page.goto("/search?q=feshedebilir"); await expect(page.getByRole("listitem").filter({ hasText: "Mietvertrag.txt" })).toContainText("Benzer anlam");
  await page.getByRole("combobox", { name: "Bilgi tabanı" }).click(); await page.getByRole("option", { name: "People" }).click(); await expect(page.getByRole("listitem").filter({ hasText: "Mietvertrag.txt" })).toHaveCount(0); await expect(page.getByText("Eşleşen bölüm yok")).toBeVisible();
  await page.goto("/search?q=feshedebilir"); await expect(page.getByRole("listitem").filter({ hasText: "Lease.txt" }).filter({ hasText: "Clause" })).toHaveCount(0); await page.getByRole("button", { name: /zayıf/ }).click(); await expect(page.getByRole("listitem").filter({ hasText: "Clause" }).first()).toBeVisible();
  const { page: empty } = await owner(browser); await empty.goto("/search?q=anything"); await expect(empty.getByText("No matching passages")).toBeVisible();
});
test("the command palette starts a search", async ({ browser }) => {
  const { page } = await library(browser); await page.goto("/home", { waitUntil: "networkidle" }); await page.keyboard.press("Control+k"); await page.getByRole("combobox").fill("garden & rooms"); await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/search\?q=garden%20%26%20rooms/); await expect(page.locator("mark").first()).toBeVisible();
});
test("a question with markup is shown as text", async ({ browser }) => {
  const { page } = await owner(browser); await page.goto(`/search?q=${encodeURIComponent('<img src=x onerror="document.title=1">')}`); await expect(page.getByText("No matching passages")).toBeVisible(); await expect(page).not.toHaveTitle("1"); expect(await page.locator("main img").count()).toBe(0);
});
test("a visitor without an account cannot search", async ({ browser }) => { const page = await visitor(browser); await page.goto("/search?q=lease"); await expect(page).toHaveURL(/sign-in/); });
for (const theme of ["light", "dark"]) test(`accessibility: search, ${theme}`, async ({ browser }) => {
  const { page } = await library(browser, { theme });
  for (const path of ["/search", "/search?q=tenant"]) { await page.goto(path, { waitUntil: "networkidle" }); const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze(); expect.soft(violations.map((v) => `${path} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]); }
});
