import { expect, test } from "@playwright/test";
import { PAGES, prefer } from "./helpers";
const NORMAL = "http://localhost:3101";
test.beforeEach(({ context }) => prefer(context, { locale: "en" }));

test("a normal installation shows no sample content in the app", async ({ page }) => {
  for (const path of ["/home", "/workspace", "/knowledge"]) {
    const body = await (await page.goto(NORMAL + path))!.text();
    expect(body, path).not.toMatch(/Nordwind|1284|品質管理/); await expect(page.getByRole("heading", { name: "Not connected yet" })).toBeVisible(); await expect(page.getByRole("note")).toHaveCount(0);
  }
});
test("preview mode always shows its banner", async ({ page }) => { for (const path of ["/home", "/workspace", "/knowledge"]) { await page.goto(path); await expect(page.getByRole("note")).toContainText("sample content"); } });
test("no page logs an error", async ({ page }) => {
  const errors: string[] = []; page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); }); page.on("pageerror", (e) => errors.push(e.message));
  for (const path of PAGES) await page.goto(path, { waitUntil: "networkidle" });
  expect(errors).toEqual([]);
});
test("language and theme apply at once and survive a reload", async ({ page }) => {
  await page.goto("/home"); await page.getByRole("button", { name: "Language" }).click(); await page.getByRole("menuitemradio", { name: "العربية" }).click();
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl"); await page.getByRole("button", { name: "المظهر" }).click(); await page.getByRole("menuitemradio", { name: "داكن" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark"); await page.reload();
  await expect(page.locator("html")).toHaveAttribute("lang", "ar"); expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(14, 19, 32)");
});
test("command palette works by keyboard and returns focus", async ({ page }) => {
  await page.goto("/home", { waitUntil: "networkidle" }); await page.getByRole("navigation").getByRole("button", { name: "Search or go to" }).focus(); await page.keyboard.press("Control+k");
  await expect(page.getByRole("dialog")).toBeVisible(); await page.keyboard.press("Escape"); await expect(page.getByRole("navigation").getByRole("button", { name: "Search or go to" })).toBeFocused();
  await page.keyboard.press("Control+k"); await page.getByRole("combobox").fill("knowl"); await page.keyboard.press("Enter"); await expect(page).toHaveURL(/knowledge/);
});
test("a dialog opened from a menu returns focus to the menu's button", async ({ page }) => {
  await page.goto("/knowledge", { waitUntil: "networkidle" }); const button = page.getByRole("button", { name: "Actions for Returns policy.pdf" });
  await button.focus(); await page.keyboard.press("Enter"); await page.getByRole("menuitem", { name: "Delete" }).focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible(); await page.keyboard.press("Escape"); await expect(button).toBeFocused();
});
test("on a phone, a claim opens its evidence and the menu navigates", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 }); await page.goto("/workspace", { waitUntil: "networkidle" });
  const claim = page.getByRole("button", { name: /costs 4%/ }); await claim.click(); const sheet = page.getByRole("dialog", { name: "Evidence" }); await expect(sheet.getByText("Rozwiązanie umowy", { exact: false })).toBeVisible();
  await page.keyboard.press("Escape"); await expect(claim).toBeFocused();
  await page.getByRole("button", { name: "Open menu" }).click(); await page.getByRole("dialog").getByRole("link", { name: "Knowledge" }).click(); await expect(page).toHaveURL(/knowledge/); await expect(page.getByRole("dialog")).toHaveCount(0);
});
test("touch targets are at least 44 px on touch screens", async ({ browser }) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 }, baseURL: "http://localhost:3100" }); await prefer(context, { locale: "en" }); const page = await context.newPage();
  for (const path of ["/", "/sign-in", "/workspace", "/knowledge"]) { await page.goto(path); const small = await page.evaluate(() => [...document.querySelectorAll("button:not(.claim), input, header a")].map((e) => ({ name: e.getAttribute("aria-label") ?? e.textContent?.slice(0, 24), r: e.getBoundingClientRect() })).filter(({ r }) => r.width > 1 && r.height > 0 && r.height < 43.5).map(({ name, r }) => `${name} ${Math.round(r.height)}`)); expect.soft(small, path).toEqual([]); }
  await context.close();
});
test("security headers are set", async ({ request }) => { const h = (await request.get("/")).headers(); expect(h["x-frame-options"]).toBe("DENY"); expect(h["x-content-type-options"]).toBe("nosniff"); expect(h["x-powered-by"]).toBeUndefined(); });
test("the landing page opens at the top on a phone, then reveals a chosen source", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 }); await page.goto("/", { waitUntil: "networkidle" }); expect(await page.evaluate(() => window.scrollY)).toBe(0);
  await page.getByRole("button", { name: /fee is waived/ }).click(); await expect(page.getByText("Two missed deliveries entitle", { exact: false })).toBeInViewport();
});
