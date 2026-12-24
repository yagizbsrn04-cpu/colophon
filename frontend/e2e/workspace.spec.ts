import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser } from "@playwright/test";
import { FULL, owner } from "./helpers";

async function office(browser: Browser, cookies: Record<string, string> = {}, name?: string) {
  const made = await owner(browser, cookies, name), { page, org, post } = made, kb = ((await (await post("/knowledge-bases", { name: "Contracts", everyone: true })).json()) as { id: string }).id;
  await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": "Lease.txt" }, data: Buffer.from("The house has a garden and a roof.\n\nTermination needs three months of notice.") });
  await expect.poll(async () => ((await (await post("/search", { query: "termination" })).json()) as { results: unknown[] }).results.length, { timeout: 40_000 }).toBeGreaterThan(0);
  await page.goto("/workspace", { waitUntil: "networkidle" }); return made;
}
const say = async (page: Awaited<ReturnType<typeof owner>>["page"], text: string) => { const box = page.getByRole("textbox", { name: "Ask about your documents" }); await box.fill(text); await box.press("Enter"); };

test("question, checked answer, source, and back after a reload", async ({ browser }) => {
  const { page } = await office(browser); await expect(page.getByText("What would you like to know?")).toBeVisible(); await say(page, "What does termination need?");
  const good = page.locator("article").getByRole("button", { name: /Termination needs three months/ }), bad = page.locator("article").getByRole("button", { name: /99/ });
  await expect(good).toHaveAttribute("data-verdict", "supported"); await expect(bad).toHaveAttribute("data-verdict", "unsupported"); await expect(page.getByText("2 claims checked")).toBeVisible(); await expect(page.locator("article")).not.toContainText("[1]");
  await good.click(); const margin = page.getByRole("complementary", { name: "Evidence" }); await expect(margin.getByRole("button", { pressed: true })).toContainText("Termination needs three months of notice.");
  await expect(page).toHaveURL(/workspace\?c=/); await page.reload(); await expect(page.getByRole("heading", { name: "What does termination need?" })).toBeVisible(); await expect(good).toBeVisible();
  await good.click(); await margin.getByRole("link", { name: "Open in the document" }).click(); await expect(page.locator("[data-found]")).toContainText("Termination needs");
});
test("no answer is said plainly and leads to the search", async ({ browser }) => {
  const { page } = await office(browser); await say(page, "termination unanswerable"); await expect(page.getByText("Your documents do not answer this")).toBeVisible(); await expect(page.locator(".claim")).toHaveCount(0); await expect(page.getByText("NOT_FOUND")).toHaveCount(0);
  await page.getByRole("link", { name: "Search the documents instead" }).click(); await expect(page).toHaveURL(/search\?q=termination/);
});
test("stopping keeps the text and frees the composer", async ({ browser }) => {
  const { page } = await office(browser); await say(page, "termination slowly"); await expect(page.locator("article p").first()).toContainText("Termination needs", { timeout: 20_000 }); await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByText("You stopped this answer.")).toBeVisible({ timeout: 20_000 }); await expect(page.locator("article").first()).toContainText("Termination needs"); await say(page, "What does termination need?"); await expect(page.locator(".claim").first()).toBeVisible({ timeout: 20_000 });
});
test("conversations: several, opened again, deleted, private", async ({ browser }) => {
  const { page } = await office(browser); await say(page, "First termination question"); await expect(page.locator(".claim")).toHaveCount(2, { timeout: 20_000 }); await say(page, "A second one"); await expect(page.locator("article")).toHaveCount(2); await expect(page.locator(".claim")).toHaveCount(4, { timeout: 20_000 });
  await page.getByRole("link", { name: "New conversation" }).click(); await expect(page.locator("article")).toHaveCount(0); await say(page, "Another termination topic"); await expect(page.locator(".claim")).toHaveCount(2, { timeout: 20_000 });
  await page.getByRole("button", { name: "Conversations" }).click(); await page.getByRole("link", { name: /First termination question/ }).click(); await expect(page.locator("article")).toHaveCount(2);
  await page.getByRole("button", { name: "Conversations" }).click(); await page.getByRole("button", { name: "Delete: First termination question" }).click(); await expect(page.getByRole("link", { name: /First termination question/ })).toHaveCount(0); await page.keyboard.press("Escape"); await expect(page.getByText("What would you like to know?")).toBeVisible();
});
test("while the model loads, asking waits and the reason is shown", async ({ browser }) => {
  const { page, org } = await office(browser); await page.route(`**/api/v1/orgs/${org}/assistant`, (r) => r.fulfill({ json: { state: "downloading", percent: 41, model: "x" } })); await page.reload();
  await expect(page.getByText("being downloaded: 41 %")).toBeVisible(); await page.getByRole("textbox", { name: "Ask about your documents" }).fill("hello"); await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
  await page.unroute(`**/api/v1/orgs/${org}/assistant`); await expect(page.getByRole("button", { name: "Send" })).toBeEnabled({ timeout: 10_000 });
});
for (const theme of ["light", "dark"]) test(`accessibility: workspace, ${theme}`, async ({ browser }) => {
  const { page } = await office(browser, { theme }); const check = async (where: string) => { const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze(); expect.soft(violations.map((v) => `${where} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]); };
  await check("empty"); await say(page, "What does termination need?"); await expect(page.locator(".claim")).toHaveCount(2, { timeout: 20_000 }); await page.locator(".claim").first().click(); await check("answer"); await page.getByRole("button", { name: "Conversations" }).click(); await expect(page.getByRole("dialog").getByRole("link")).toBeVisible(); await page.waitForTimeout(400); await check("history");
});
