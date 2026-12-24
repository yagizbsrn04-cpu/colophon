import { expect, test } from "@playwright/test";
import { FULL, mail, owner, PASSWORD, visitor } from "./helpers";

test("sign up, sign out, fail, sign in", async ({ browser }) => {
  const page = await visitor(browser), email = mail();
  await page.goto("/"); await page.getByRole("link", { name: "Create account" }).click();
  await page.getByRole("button", { name: "Create account" }).click(); await expect(page.getByLabel("Your name")).toBeFocused();
  await page.getByLabel("Your name").fill("Yağız"); await page.getByLabel("Organisation name").fill("Colophon A.Ş."); await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("password123456"); await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "harder to guess" })).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD); await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/home/); await expect(page.getByRole("button", { name: /Yağız.*Colophon A\.Ş\./ })).toBeVisible();
  expect(await page.evaluate(() => document.cookie)).not.toContain("session");
  await page.getByRole("button", { name: /Yağız/ }).click(); await page.getByRole("menuitem", { name: "Sign out" }).click(); await expect(page).toHaveURL(/sign-in/);
  await page.goto("/settings/members"); await expect(page).toHaveURL(/sign-in/);
  await page.getByLabel("Email").fill(email); await page.getByLabel("Password").fill("not-my-password"); await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "not correct" })).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD); await page.getByRole("button", { name: "Sign in" }).click(); await expect(page).toHaveURL(/home/);
});
test("invite, join, change role, remove", async ({ browser }) => {
  const { page: boss } = await owner(browser), guest = await visitor(browser), email = mail();
  await boss.goto("/settings/members"); await boss.getByLabel("Email").fill(email); await boss.getByRole("button", { name: "Invite member" }).click();
  const link = (await boss.getByRole("status").locator("code").textContent())!; expect(link).toContain(`${FULL}/invite#`);
  await expect(boss.getByText(email)).toBeVisible();
  await guest.goto(link); await expect(guest.getByText("Join Nordwind")).toBeVisible(); await expect(guest.getByText(`${email} is invited as Viewer.`)).toBeVisible();
  await guest.getByLabel("Your name").fill("Vera"); await guest.getByLabel("Password").fill(PASSWORD); await guest.getByRole("button", { name: "Join" }).click(); await expect(guest).toHaveURL(/home/);
  await guest.goto("/settings/members"); await expect(guest.getByText("Olga")).toBeVisible();
  await expect(guest.getByRole("button", { name: "Invite member" })).toHaveCount(0); await expect(guest.getByRole("link", { name: "Audit log" })).toHaveCount(0);
  await boss.reload(); await boss.getByRole("combobox", { name: "Role: Vera" }).click(); await boss.getByRole("option", { name: "Administrator" }).click(); await expect(boss.getByText("Saved").first()).toBeVisible();
  await guest.reload(); await expect(guest.getByRole("link", { name: "Audit log" })).toBeVisible();
  await boss.getByRole("listitem").filter({ hasText: "Vera" }).getByRole("button", { name: "Remove" }).click(); await boss.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(boss.getByRole("listitem").filter({ hasText: "Vera" })).toHaveCount(0);
  await guest.reload(); await expect(guest.getByText("You are not in an organisation yet", { exact: false })).toBeVisible();
  await boss.goto("/settings/audit"); for (const text of ["Member removed", "Role changed", "Invitation accepted", "Invitation created", "Organisation created"]) await expect(boss.getByText(text)).toBeVisible();
});
test("an invitation for someone else is explained", async ({ browser }) => {
  const { post } = await owner(browser), { page: other } = await owner(browser, {}, "Otto"), email = mail();
  const { token } = (await (await post("/invitations", { email, role: "viewer" })).json()) as { token: string };
  await other.goto(`/invite#${token}`); await expect(other.getByText(`This invitation is for ${email}`, { exact: false })).toBeVisible(); await expect(other.getByRole("button", { name: "Join" })).toHaveCount(0);
  await other.goto("/"); await other.goto("/invite#not-a-real-token-at-all"); await expect(other.getByText("not valid any more", { exact: false })).toBeVisible();
});
test("teams and API keys", async ({ browser }) => {
  const { page } = await owner(browser);
  await page.goto("/settings/teams"); await page.getByLabel("Name").fill("Legal"); await page.getByRole("button", { name: "Create team" }).click(); await expect(page.getByRole("heading", { name: "Legal" })).toBeVisible();
  await page.getByRole("button", { name: "Add member" }).click(); await page.getByRole("menuitem", { name: "Olga" }).click(); await expect(page.getByRole("button", { name: "Remove Olga from the team" })).toBeVisible();
  await page.goto("/settings/api-keys"); await page.getByLabel("Name").fill("Script"); await page.getByRole("button", { name: "Create API key" }).click();
  const key = (await page.getByRole("status").locator("code").textContent())!; expect(key).toMatch(/^clp_/); await page.reload(); await expect(page.getByText("Script")).toBeVisible(); expect(await page.content()).not.toContain(key);
});
test("password change signs out other devices", async ({ browser }) => {
  const { page, email } = await owner(browser), other = await visitor(browser);
  await other.request.post("/api/v1/auth/sign-in", { headers: { origin: FULL }, data: { email, password: PASSWORD } }); await other.goto("/home"); await expect(other).toHaveURL(/home/);
  await page.goto("/settings/profile"); await expect(page.getByText("This device")).toBeVisible();
  await page.getByLabel("Current password").fill(PASSWORD); await page.getByLabel("New password").fill("quiet-lantern-orbit-55"); await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("Password changed", { exact: false }).first()).toBeVisible(); await other.reload(); await expect(other).toHaveURL(/sign-in/);
});
test("another website cannot use the session through the web app", async ({ browser }) => {
  const { page, org } = await owner(browser);
  const r = await page.request.post(`/api/v1/orgs/${org}/teams`, { headers: { origin: "https://evil.example" }, data: { name: "x" } }); expect(r.status()).toBe(403);
  for (const path of ["/api/v1/../../metrics", "/api/v1/%2e%2e/%2e%2e/metrics", "/api/v1/..%2f..%2fmetrics"]) expect((await page.request.get(FULL + path)).status(), path).toBe(404);
});
test("a stopped server is explained", async ({ browser }) => {
  const page = await visitor(browser, { session: "x".repeat(43) }); await page.goto("http://localhost:3103/home");
  await expect(page.getByText("The service cannot be reached", { exact: false })).toBeVisible();
});
test("no connected page logs an error", async ({ browser }) => {
  const { page } = await owner(browser), errors: string[] = []; page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); }); page.on("pageerror", (e) => errors.push(e.message));
  for (const p of ["/home", "/workspace", "/knowledge", "/settings/members", "/settings/teams", "/settings/organization", "/settings/api-keys", "/settings/audit", "/settings/profile"]) await page.goto(p, { waitUntil: "networkidle" });
  expect(errors).toEqual([]);
});
test("times are shown in the person's own time zone", async ({ browser }) => {
  const { page, org } = await owner(browser), { entries } = (await (await page.request.get(`/api/v1/orgs/${org}/audit`)).json()) as { entries: { created_at: string }[] }, at = new Date(entries[0]!.created_at);
  const context = await browser.newContext({ baseURL: FULL, timezoneId: "Asia/Kolkata", storageState: await page.context().storageState() }), far = await context.newPage(); await far.goto("/settings/audit");
  await expect(far.locator("time").first()).toContainText(new Intl.DateTimeFormat("en", { timeStyle: "short", timeZone: "Asia/Kolkata" }).format(at));
});
