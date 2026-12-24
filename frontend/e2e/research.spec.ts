import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { FULL, owner } from "./helpers";

async function office(browser: Browser, cookies: Record<string, string> = {}) {
  const made = await owner(browser, cookies), { page, org, post } = made, kb = ((await (await post("/knowledge-bases", { name: "Contracts", everyone: true })).json()) as { id: string }).id;
  await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": "Lease.txt" }, data: Buffer.from("The house has a garden and a roof.\n\nTermination needs three months of notice.") });
  await expect.poll(async () => ((await (await post("/search", { query: "termination" })).json()) as { results: unknown[] }).results.length, { timeout: 40_000 }).toBeGreaterThan(0);
  await page.goto("/research", { waitUntil: "networkidle" }); return made;
}
const begin = async (page: Page, topic: string) => { await page.locator("main textarea").fill(topic); await page.locator("main form button[type=submit]").click(); await expect(page).toHaveURL(/research\?r=/); };
const finished = (page: Page) => expect(page.getByText(/claims checked/)).toBeVisible({ timeout: 60_000 });

test("a topic becomes a report with sources, a summary and open questions", async ({ browser }) => {
  const { page } = await office(browser); await expect(page.getByRole("button", { name: "Start research" })).toBeDisabled(); await begin(page, "Termination of the lease"); await finished(page);
  await expect(page.getByRole("heading", { name: "Report on the lease" })).toBeVisible(); await expect(page.getByRole("heading", { name: "Summary" })).toBeVisible(); await expect(page.getByText("Added after reading the first answers")).toBeVisible();
  const open = page.locator("section", { has: page.getByRole("heading", { name: "Not answered by your documents" }) }); await expect(open.getByText("What is said about the garden, unanswerable?", { exact: true })).toBeVisible(); await expect(open.getByText(/in other words/)).toBeVisible();
  const numbers = await page.locator(".claim sup").allTextContents(); expect(numbers).toEqual(numbers.map((_, i) => String(i + 1))); expect(numbers.length).toBeGreaterThan(5);
  const margin = page.getByRole("complementary", { name: "Evidence" }); await page.locator(".claim").nth(4).click(); await expect(margin.getByRole("button", { pressed: true })).toContainText("5"); await expect(page.locator(".claim[data-verdict=unsupported]").first()).toContainText("99");
  await margin.getByRole("link", { name: "Open in the document" }).click(); await expect(page.locator("[data-found]")).toContainText("Termination needs");
});
test("the work goes on while the page is closed; the list leads back", async ({ browser }) => {
  const { page } = await office(browser); await begin(page, "Termination of the lease"); await page.goto("/home"); await page.waitForTimeout(1000); await page.goto("/research");
  await expect(page.getByText("Complete")).toBeVisible({ timeout: 60_000 }); await page.getByRole("link", { name: /Report on the lease/ }).click(); await finished(page);
  await page.goto("/research"); await page.getByRole("button", { name: "Delete: Report on the lease" }).click(); await expect(page.getByRole("link", { name: /Report on the lease/ })).toHaveCount(0);
});
test("stop keeps what is finished, continue completes it", async ({ browser }) => {
  const { page } = await office(browser); await begin(page, "Termination of the lease, slowly"); await expect(page.getByText("Writing the section").first()).toBeVisible({ timeout: 60_000 }); await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText("You stopped this research.")).toBeVisible(); await expect(page.getByText("Not started").first()).toBeVisible(); await page.getByRole("button", { name: "Continue" }).click(); await expect(page.getByText("You stopped this research.")).toHaveCount(0); await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
});
test("nothing about the topic is said plainly", async ({ browser }) => {
  const { page } = await office(browser); await begin(page, "zebra kingdom"); await expect(page.getByText("Your documents say nothing about this topic")).toBeVisible({ timeout: 60_000 }); await expect(page.locator(".claim")).toHaveCount(0);
});
test("on paper: white, without navigation, with all sources", async ({ browser }) => {
  const { page } = await office(browser, { theme: "dark" }); await begin(page, "Termination of the lease"); await finished(page); await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("navigation")).toHaveCount(0); await expect(page.getByRole("button", { name: "Print or save as PDF" })).toBeHidden(); expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(247, 248, 251)");
  await expect(page.locator("section li q").first()).toBeVisible(); expect(await page.locator("section li q").count()).toBe(await page.locator(".claim").count()); await page.pdf({ path: "../screenshots/phase8-research.pdf" }).catch(() => {});
});
for (const [locale, width] of [["tr", 360], ["ar", 390], ["de", 1000], ["ja", 1440]] as const) test(`research fits: ${locale} at ${width}`, async ({ browser }) => {
  const { page } = await office(browser, { locale }); await page.setViewportSize({ width, height: 900 }); const fits = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await fits(); await begin(page, "termination"); await expect(page.locator(".claim").first()).toBeVisible({ timeout: 60_000 }); await expect(page.getByRole("status")).toHaveCount(0, { timeout: 60_000 }); await fits(); await page.screenshot({ path: `../screenshots/phase8-research-${locale}-${width}.png`, fullPage: true });
});
for (const theme of ["light", "dark"]) test(`accessibility: research, ${theme}`, async ({ browser }) => {
  const { page } = await office(browser, { theme }); const check = async (where: string) => { const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze(); expect.soft(violations.map((v) => `${where} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]); };
  await check("start"); await page.screenshot({ path: `../screenshots/phase8-research-start-${theme}.png` }); await begin(page, "Termination of the lease, slowly"); await expect(page.getByText("Writing the section").first()).toBeVisible({ timeout: 60_000 }); await check("running"); await page.screenshot({ path: `../screenshots/phase8-research-running-${theme}.png` }); await page.getByRole("button", { name: "Stop" }).click(); await expect(page.getByText("You stopped this research.")).toBeVisible(); await check("stopped");
  await page.goto("/research"); await begin(page, "Termination of the lease"); await finished(page); await page.locator(".claim").first().click(); await check("report"); await page.screenshot({ path: `../screenshots/phase8-research-report-${theme}.png`, fullPage: true });
});
