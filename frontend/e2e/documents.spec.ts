import { randomUUID } from "node:crypto";
import { writeFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { FULL, mail, owner, PASSWORD, visitor } from "./helpers";

const LEASE = "Lease agreement\n\nThe tenant may end the lease in writing three months before the end of a year.\n\nThe rent is due on the third working day of every month.";
const file = (name: string, body: string | Buffer = `${LEASE}\n\n${randomUUID()}`) => ({ name, mimeType: "application/octet-stream", buffer: Buffer.from(body) });
const ready = (page: Page, name: string) => expect(page.getByRole("row").filter({ hasText: name }).getByText("Ready").filter({ visible: true })).toBeVisible({ timeout: 40_000 });
const act = async (page: Page, name: string, item: string) => { await page.getByRole("button", { name: `Actions for ${name}` }).click(); await page.getByRole("menuitem", { name: item, exact: true }).click(); };
async function withBase(browser: Browser, everyone = true) {
  const made = await owner(browser), r = await made.post("/knowledge-bases", { name: "Contracts", everyone });
  await made.page.goto("/knowledge"); await expect(made.page.getByText("No documents here yet")).toBeVisible();
  return { ...made, kb: ((await r.json()) as { id: string }).id };
}
async function colleague(browser: Browser, post: Awaited<ReturnType<typeof owner>>["post"], role: string) {
  const page = await visitor(browser), email = mail(), { token } = (await (await post("/invitations", { email, role })).json()) as { token: string };
  await page.goto(`/invite#${token}`); await page.getByLabel("Your name").fill("Vera"); await page.getByLabel("Password").fill(PASSWORD); await page.getByRole("button", { name: "Join" }).click(); await expect(page).toHaveURL(/home/);
  return page;
}

test("from an empty organisation to a readable document", async ({ browser }) => {
  const { page } = await owner(browser); await page.goto("/knowledge");
  await page.getByRole("button", { name: "Create knowledge base" }).click(); await page.getByLabel("Name").fill("Contracts"); await page.getByRole("dialog").getByRole("button", { name: "Create knowledge base" }).click();
  await expect(page.getByRole("combobox", { name: "Knowledge base" })).toHaveText("Contracts");
  await page.getByTestId("files").setInputFiles([file("Lease Örnek 1.txt"), file("Prices.csv", "Product;Price\nChair;45\nTable;120\n")]);
  await ready(page, "Lease Örnek 1"); await ready(page, "Prices");
  await page.getByRole("link", { name: "Lease Örnek 1" }).click(); await expect(page).toHaveURL(/knowledge\/[0-9a-f-]{36}/);
  await expect(page.getByText("three months before the end of a year")).toBeVisible(); await expect(page.getByText("English")).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download: Version 1" }).click()]); expect(download.suggestedFilename()).toBe("Lease Örnek 1.txt");
  await page.getByRole("link", { name: "Back to documents" }).click(); await expect(page.getByRole("link", { name: "Prices" })).toBeVisible();
});
test("every refused file says why", async ({ browser }) => {
  const { page } = await withBase(browser), same = file("One.txt");
  await page.getByTestId("files").setInputFiles(same); await ready(page, "One");
  await page.getByTestId("files").setInputFiles([{ ...same, name: "Two.txt" }, file("photo.png", "x"), file("fake.pdf", "not a pdf"), file("empty.txt", "")]);
  const list = page.getByRole("list", { name: "Uploading" });
  await expect(list.getByRole("listitem").filter({ hasText: "Two.txt" })).toContainText("already here"); await expect(list.getByRole("listitem").filter({ hasText: "photo.png" })).toContainText("not supported");
  await expect(list.getByRole("listitem").filter({ hasText: "fake.pdf" })).toContainText("does not match"); await expect(list.getByRole("listitem").filter({ hasText: "empty.txt" })).toContainText("empty");
  await list.getByRole("button", { name: "Close: photo.png" }).click(); await expect(list.getByText("photo.png")).toHaveCount(0);
});
test("a 40 MB file passes through the web server", async ({ browser }, info) => {
  const { page } = await withBase(browser), path = (name: string, data: Buffer) => { writeFileSync(info.outputPath(name), data); return info.outputPath(name); };
  const line = Buffer.from("word ".repeat(200) + "\n"), big = Buffer.concat(Array.from({ length: 40_000 }, () => line)); expect(big.length).toBeGreaterThan(40_000_000);
  await page.getByTestId("files").setInputFiles(path("Big.txt", big)); await expect(page.getByRole("link", { name: "Big" })).toBeVisible({ timeout: 40_000 });
  await page.getByTestId("files").setInputFiles(path("Bigger.txt", Buffer.concat([big, big]))); await expect(page.getByText("larger than 50 MB")).toBeVisible();
});
test("folders, moving, tags, search and the archive", async ({ browser }) => {
  const { page } = await withBase(browser); await page.getByTestId("files").setInputFiles([file("Alpha.txt"), file("Beta.txt")]); await ready(page, "Alpha"); await ready(page, "Beta");
  await page.getByRole("button", { name: "More actions" }).click(); await page.getByRole("menuitem", { name: "New folder" }).click(); await page.getByLabel("Name").fill("2026"); await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("button", { name: "2026", exact: true })).toBeVisible();
  await act(page, "Alpha", "Move"); await page.getByRole("combobox", { name: "Folder" }).click(); await page.getByRole("option", { name: "2026" }).click(); await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("link", { name: "Alpha" })).toHaveCount(0); await act(page, "2026", "Delete"); await expect(page.getByText("Empty the folder first.").first()).toBeVisible();
  await page.getByRole("button", { name: "2026", exact: true }).click(); await expect(page.getByRole("link", { name: "Alpha" })).toBeVisible(); await page.goBack(); await expect(page.getByRole("link", { name: "Beta" })).toBeVisible();
  await act(page, "Beta", "Tags"); await page.getByRole("textbox", { name: "Tags" }).fill("rent, Berlin"); await page.getByRole("button", { name: "Save changes" }).click(); await expect(page.getByText("Berlin, rent")).toBeVisible();
  await page.getByLabel("Filter documents").fill("alph"); await expect(page.getByRole("link", { name: "Alpha" })).toBeVisible(); await expect(page.getByRole("link", { name: "Beta" })).toHaveCount(0); await page.getByLabel("Filter documents").fill("");
  await act(page, "Beta", "Archive"); await expect(page.getByRole("link", { name: "Beta" })).toHaveCount(0);
  await page.getByLabel("Show archive").click(); await expect(page.getByRole("link", { name: "Beta" })).toBeVisible(); await act(page, "Beta", "Restore"); await expect(page.getByText("No matching documents")).toBeVisible();
});
test("versions: replace, fall back, keep the good one", async ({ browser }) => {
  const { page } = await withBase(browser); await page.getByTestId("files").setInputFiles(file("Policy.txt", "Returns are possible for thirty days after delivery.")); await ready(page, "Policy"); await page.getByRole("link", { name: "Policy" }).click();
  await page.getByTestId("version").setInputFiles(file("Policy v2.txt", "Returns are possible for ninety days after delivery.")); await expect(page.getByText("ninety days")).toBeVisible({ timeout: 40_000 }); await expect(page.getByText("thirty days")).toHaveCount(0);
  await page.getByRole("button", { name: "Use again" }).click(); await expect(page.getByText("thirty days")).toBeVisible({ timeout: 40_000 }); await expect(page.getByText("Version 3 (In use)")).toBeVisible();
  await page.getByRole("button", { name: "Actions for Policy" }).click(); await page.getByRole("menuitem", { name: "Delete" }).click(); await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click(); await expect(page).toHaveURL(/knowledge\?kb=/); await expect(page.getByText("No documents here yet")).toBeVisible();
  await page.goto("/settings/audit"); for (const text of ["Document added", "New version added", "Document deleted", "Knowledge base created"]) await expect(page.getByText(text).first()).toBeVisible();
});
test("a restricted document is invisible to a colleague, by list and by link", async ({ browser }) => {
  const { page, post } = await withBase(browser), vera = await colleague(browser, post, "viewer"); await page.getByTestId("files").setInputFiles([file("Salaries.txt"), file("Handbook.txt")]); await ready(page, "Salaries"); await ready(page, "Handbook");
  await vera.goto("/knowledge"); await expect(vera.getByRole("link", { name: "Salaries" })).toBeVisible(); await expect(vera.getByRole("button", { name: "Upload files" })).toHaveCount(0); await expect(vera.getByRole("button", { name: /Actions for/ })).toHaveCount(0);
  const link = (await vera.getByRole("link", { name: "Salaries" }).getAttribute("href"))!;
  await act(page, "Salaries", "Access"); await page.getByLabel("Only selected people can read this document").click(); await page.getByRole("button", { name: "Save changes" }).click(); await expect(page.getByRole("dialog")).toHaveCount(0);
  await vera.reload(); await expect(vera.getByRole("link", { name: "Handbook" })).toBeVisible(); await expect(vera.getByRole("link", { name: "Salaries" })).toHaveCount(0);
  await vera.goto(link); await expect(vera.getByText("This page could not be loaded")).toBeVisible(); await expect(vera.getByText("three months")).toHaveCount(0);
  await act(page, "Salaries", "Access"); await page.getByRole("button", { name: "Add person or team" }).click(); await page.getByRole("menuitem", { name: "Vera" }).click(); await page.getByRole("button", { name: "Save changes" }).click(); await expect(page.getByRole("dialog")).toHaveCount(0);
  await vera.reload(); await expect(vera.getByText("three months").first()).toBeVisible();
});
test("a closed knowledge base is not named to others, and can be shared", async ({ browser }) => {
  const { page, post } = await withBase(browser, false), vera = await colleague(browser, post, "editor"); await vera.goto("/knowledge"); await expect(vera.getByText("No knowledge base yet")).toBeVisible();
  await page.getByRole("button", { name: "More actions" }).click(); await page.getByRole("menuitem", { name: "Access" }).click(); await page.getByRole("button", { name: "Add person or team" }).click(); await page.getByRole("menuitem", { name: "Vera" }).click();
  await page.getByRole("combobox", { name: "Access: Vera" }).click(); await page.getByRole("option", { name: "Can edit" }).click(); await page.getByRole("button", { name: "Save changes" }).click(); await expect(page.getByRole("dialog")).toHaveCount(0);
  await vera.reload(); await vera.getByTestId("files").setInputFiles(file("From Vera.txt")); await ready(vera, "From Vera");
});
test("more than one page of documents", async ({ browser }) => {
  const { page, org, kb } = await withBase(browser);
  for (let i = 0; i < 55; i++) expect((await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": `Paper%20${i}.txt` }, data: Buffer.from(`Paper number ${i}`) })).status()).toBe(201);
  await page.reload(); await expect(page.getByRole("link", { name: /^Paper/ })).toHaveCount(50); await page.getByRole("button", { name: "Show more" }).click(); await expect(page.getByRole("link", { name: /^Paper/ })).toHaveCount(55);
});
for (const theme of ["light", "dark"]) test(`accessibility: documents, ${theme}`, async ({ browser }) => {
  const { page, post } = await owner(browser, { theme }); await post("/knowledge-bases", { name: "Contracts", everyone: true }); await page.goto("/knowledge"); await page.getByTestId("files").setInputFiles([file("Lease.txt"), file("Blank.txt", "  \n ")]); await ready(page, "Lease"); await page.getByTestId("files").setInputFiles(file("x.png"));
  const check = async (where: string) => { const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze(); expect.soft(violations.map((v) => `${where} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]); };
  await expect(page.getByText("not supported")).toBeVisible(); await check("list"); await act(page, "Lease", "Access"); await page.getByLabel("Only selected people").click(); await check("access"); await page.keyboard.press("Escape"); await page.getByRole("link", { name: "Lease" }).click(); await expect(page.getByText("three months")).toBeVisible(); await check("document");
});
