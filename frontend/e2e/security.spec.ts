import { expect, test } from "@playwright/test";
import { FULL, owner, PAGES } from "./helpers";
const nonce = (policy: string) => /'nonce-([^']+)'/.exec(policy)?.[1] ?? "";
test("every page runs under a strict policy and breaks none of its rules", async ({ browser }) => {
  const { page } = await owner(browser), blocked: string[] = []; page.on("console", (m) => { if (/Content Security Policy|violates/i.test(m.text())) blocked.push(`${page.url()}: ${m.text()}`); });
  const seen = new Set<string>();
  for (const path of [...PAGES, "/evaluation", "/integrations", "/settings/members", "/settings/system", "/look"]) { const r = await page.goto(path, { waitUntil: "networkidle" }), policy = r?.headers()["content-security-policy"] ?? ""; expect(policy, path).toContain("'strict-dynamic'"); expect(policy, path).toContain("frame-ancestors 'none'"); seen.add(nonce(policy)); }
  expect(blocked).toEqual([]); expect(seen.size, "a new value for every page").toBe(PAGES.length + 5);
});
test("a program that gets into a page does not run", async ({ browser }) => {
  const { page } = await owner(browser); await page.goto("/home");
  expect(await page.evaluate(async () => { const s = document.createElement("div"); s.innerHTML = "<img src=x onerror='window.hacked = 1'>"; document.body.append(s); const t = document.createElement("a"); t.href = "javascript:window.hacked = 2"; document.body.append(t); t.click(); await new Promise((r) => setTimeout(r, 500)); return (window as { hacked?: number }).hacked ?? 0; })).toBe(0);
  expect(await page.evaluate(() => fetch("https://example.com/").then(() => "sent", () => "blocked"))).toBe("blocked");
});
test("text from a document stays text", async ({ browser }) => {
  const { page, org, post } = await owner(browser), kb = ((await (await post("/knowledge-bases", { name: "<img src=x onerror=alert(1)>", everyone: true })).json()) as { id: string }).id; let alerted = false; page.on("dialog", (d) => { alerted = true; void d.dismiss(); });
  await page.request.post(`/api/v1/orgs/${org}/knowledge-bases/${kb}/documents`, { headers: { origin: FULL, "content-type": "application/octet-stream", "x-file-name": encodeURIComponent("<svg onload=alert(2)>.txt") }, data: Buffer.from("Termination <script>alert(3)</script> needs a letter.") });
  await expect.poll(async () => ((await (await post("/search", { query: "termination" })).json()) as { results: unknown[] }).results.length, { timeout: 40_000 }).toBeGreaterThan(0);
  await page.goto("/search?q=termination"); await expect(page.getByText("<script>alert(3)</script>")).toBeVisible(); await page.goto("/knowledge"); await expect(page.getByText("<svg onload=alert(2)>.txt")).toBeVisible(); expect(alerted).toBe(false);
});
