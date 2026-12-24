import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { FULL, owner } from "./helpers";

const LEASE = "The house has a garden, a roof and a cellar, and it is let to one family for an unlimited time from the first of March. The rooms are painted by the landlord every five years.\n\nTermination needs three months of notice, a letter that is signed by hand, and it has to arrive before the first working day of a month. The deposit amounts to 900 euro.";
async function office(browser: Browser, cookies: Record<string, string> = {}, to = "/evaluation") {
  const made = await owner(browser, cookies), { page, org, post } = made, kb = ((await (await post("/knowledge-bases", { name: "Contracts", everyone: true })).json()) as { id: string }).id;
  await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": "Lease.txt" }, data: Buffer.from(LEASE) });
  await expect.poll(async () => ((await (await post("/search", { query: "termination" })).json()) as { results: unknown[] }).results.length, { timeout: 40_000 }).toBeGreaterThan(0);
  await page.goto(to, { waitUntil: "networkidle" }); return made;
}
const add = async (page: Page, question: string, expected?: string) => {
  await page.getByRole("button", { name: "Add a question" }).click(); const box = page.getByRole("dialog"); await box.getByLabel("Question", { exact: true }).fill(question);
  if (expected) await box.getByLabel("Expected").fill(expected); else await box.getByRole("checkbox").click(); await box.getByRole("button", { name: "Add a question" }).click(); await expect(box).toHaveCount(0);
};
test("questions are prepared from documents, measured, and measured again", async ({ browser }) => {
  const { page } = await office(browser); await page.getByRole("button", { name: "Prepare questions from my documents" }).click();
  await expect(page.getByRole("heading", { name: /^Questions/ })).toBeVisible({ timeout: 60_000 }); await expect(page.getByRole("button", { name: "Stop" })).toHaveCount(0, { timeout: 60_000 }); await expect(page.getByText("Not measured yet").first()).toBeVisible(); await expect(page.getByRole("link", { name: "Lease.txt" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Start measuring" }).click(); await expect(page.getByText("Correct answers").first()).toBeVisible({ timeout: 60_000 }); await expect(page.getByText(/Right passage in place 1/).first()).toBeVisible(); await expect(page.getByText(/The same model writes and grades/)).toBeVisible(); await expect(page.getByText(/^Before:/)).toHaveCount(0);
  await page.getByRole("button", { name: "Start measuring" }).click(); await expect(page.getByText(/Before:/).first()).toBeVisible({ timeout: 60_000 }); await expect(page.getByRole("heading", { name: "Change between measurements" })).toBeVisible();
});
test("own questions: a right answer, an invented one, and deleting", async ({ browser }) => {
  const { page } = await office(browser); await add(page, "What does termination need?", "The deposit amounts to 900 euro."); await add(page, "Who may use the garden?"); await page.getByRole("button", { name: "Start measuring" }).click();
  const items = page.locator("main li"); await expect(items.filter({ hasText: "Wrong" })).toContainText("Who may use the garden?", { timeout: 60_000 }); await expect(items.filter({ hasText: "termination" })).toContainText("Correct"); await expect(items.first()).toContainText("garden"); await expect(page.locator("dl")).toContainText("0 / 1");
  await page.getByRole("button", { name: "Delete: Who may use the garden?" }).click(); await expect(items).toHaveCount(1);
});
test("home shows real figures, and says when there are none", async ({ browser }) => {
  const { page } = await office(browser, {}, "/home"); await expect(page.getByText("No questions in the last 14 days")).toBeVisible(); await expect(page.getByText("No data yet")).toHaveCount(2); await expect(page.getByText("Nothing needs your attention.")).toBeVisible();
  await page.goto("/workspace", { waitUntil: "networkidle" }); const box = page.getByRole("textbox", { name: "Ask about your documents" }); for (const [i, q] of ["What does termination need?", "termination unanswerable"].entries()) { await box.fill(q); await box.press("Enter"); await expect(page.locator("article")).toHaveCount(i + 1); await expect(page.getByRole("status")).toHaveCount(0, { timeout: 30_000 }); }
  await page.goto("/home"); await expect(page.getByRole("table", { name: "Questions per day" })).toContainText("2"); await expect(page.getByText("1 question had no answer in the documents")).toBeVisible(); await expect(page.locator("dl")).toContainText("50%");
});
test("a new organisation is led to its first document", async ({ browser }) => { const { page } = await owner(browser); await page.goto("/home"); await expect(page.getByText("No documents yet")).toBeVisible(); await page.locator("main").getByRole("link", { name: "Knowledge" }).click(); await expect(page).toHaveURL(/knowledge/); });
for (const [locale, width] of [["tr", 360], ["ar", 390], ["de", 1000], ["tr", 1440]] as const) test(`home and evaluation fit: ${locale} at ${width}`, async ({ browser }) => {
  const { page, post } = await office(browser, { locale }); await page.setViewportSize({ width, height: 900 }); const fits = async (name: string) => { expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0); await page.screenshot({ path: `../screenshots/phase9-${name}-${locale}-${width}.png`, fullPage: true }); };
  await fits("start"); await post("/evaluation/cases", { question: "What does termination need?", kind: "answer", expected: "The deposit amounts to 900 euro." }); await post("/evaluation/cases", { question: "Who may use the garden?", kind: "none" });
  for (let i = 0; i < 2; i++) { await page.reload(); const button = page.locator("main header button").nth(1); await expect(button).toBeEnabled({ timeout: 30_000 }); await button.click(); await expect(page.locator("dl")).toBeVisible({ timeout: 60_000 }); await expect(page.getByRole("progressbar")).toHaveCount(0, { timeout: 60_000 }); }
  await fits("evaluation"); await page.request.post(page.url().replace(/evaluation$/, "api/v1/me"), {}).catch(() => {}); await page.goto("/home", { waitUntil: "networkidle" }); await fits("home");
});
for (const theme of ["light", "dark"]) test(`accessibility: home and evaluation, ${theme}`, async ({ browser }) => {
  const { page } = await office(browser, { theme }); const check = async (where: string) => { const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze(); expect.soft(violations.map((v) => `${where} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]); };
  await check("start"); await add(page, "Who may use the garden?"); await add(page, "What does termination need?", "The deposit amounts to 900 euro."); await page.getByRole("button", { name: "Add a question" }).click(); await page.waitForTimeout(300); await check("dialog"); await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Start measuring" }).click(); await expect(page.getByText("Correct answers").first()).toBeVisible({ timeout: 60_000 }); await expect(page.getByRole("button", { name: "Start measuring" })).toBeEnabled(); await page.waitForTimeout(400); await check("results"); await page.goto("/home", { waitUntil: "networkidle" }); await check("home");
});
