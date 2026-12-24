import { randomUUID } from "node:crypto";
import type { Browser, BrowserContext, Page } from "@playwright/test";
export const prefer = (context: BrowserContext, values: Record<string, string>) => context.addCookies(Object.entries(values).map(([name, value]) => ({ name, value, domain: "localhost", path: "/" })));
export const PAGES = ["/", "/sign-in", "/home", "/workspace", "/knowledge", "/search", "/research", "/design"];
export const FULL = "http://localhost:3102";
export const SETTINGS = ["members", "teams", "organization", "api-keys", "audit", "profile"].map((p) => `/settings/${p}`);
export const PASSWORD = "violet-kettle-harbour-92";
export const mail = () => `${randomUUID()}@example.test`;
/** A new visitor of the full product. Each has an own address, so that sign-up limits do not mix the tests. */
export async function visitor(browser: Browser, cookies: Record<string, string> = {}): Promise<Page> {
  const n = () => Math.floor(Math.random() * 250);
  const context = await browser.newContext({ baseURL: FULL, extraHTTPHeaders: { "x-forwarded-for": `10.${n()}.${n()}.${n()}` } });
  await prefer(context, { locale: "en", ...cookies });
  return context.newPage();
}
/** Signs up through the API, for tests that are not about signing up. */
export async function owner(browser: Browser, cookies: Record<string, string> = {}, name = "Olga") {
  const page = await visitor(browser, cookies), email = mail();
  const r = await page.request.post("/api/v1/auth/sign-up", { headers: { origin: FULL }, data: { name, email, password: PASSWORD, organization: "Nordwind" } });
  if (r.status() !== 201) throw new Error(await r.text());
  const org = ((await r.json()) as { organization_id: string }).organization_id;
  const post = (path: string, data: object) => page.request.post(`/api/v1/orgs/${org}${path}`, { headers: { origin: FULL }, data });
  return { page, email, org, post };
}
