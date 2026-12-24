import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { directionOf, LOCALES } from "../lib/locales";
import { owner, PAGES, prefer, SETTINGS, visitor } from "./helpers";

for (const theme of ["light", "dark"]) for (const locale of ["en", "ar"]) test(`accessibility: ${theme}, ${locale}`, async ({ page, context }) => {
  await prefer(context, { theme, locale });
  for (const path of PAGES) {
    await page.goto(path);
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect.soft(violations.map((v) => `${path} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 4).join(" | ")}`)).toEqual([]);
  }
});
for (const theme of ["light", "dark"]) for (const accent of ["blue", "magenta", "slate"]) test(`accessibility: ${theme}, ${accent} accent`, async ({ page, context }) => {
  await prefer(context, { theme, accent, locale: "en" });
  for (const path of ["/", "/workspace", "/knowledge", "/design"]) {
    await page.goto(path); if (path === "/workspace") await page.locator(".claim").first().click();
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
    expect.soft(violations.map((v) => `${path} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]);
  }
});
for (const locale of LOCALES) test(`layout: ${locale} fits every width`, async ({ page, context }) => {
  await prefer(context, { locale });
  for (const width of [360, 820, 1200, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const path of PAGES) {
      await page.goto(path);
      await expect(page.locator("html")).toHaveAttribute("lang", locale); await expect(page.locator("html")).toHaveAttribute("dir", directionOf(locale));
      const over = await page.evaluate(() => {
        const w = document.documentElement.clientWidth;
        const clipped = [...document.querySelectorAll("nav a, nav button, h1, button, th, dt")].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 1 && getComputedStyle(e).visibility !== "hidden" && !e.closest(".sr-only") && (r.right > w + 1 || r.left < -1); }).map((e) => e.textContent?.slice(0, 30));
        return { scroll: document.documentElement.scrollWidth - w, clipped };
      });
      expect.soft(over, `${path} at ${width}`).toEqual({ scroll: 0, clipped: [] });
    }
  }
});
for (const locale of LOCALES) test(`font: ${locale} heading uses IBM Plex only`, async ({ page, context }) => {
  await prefer(context, { locale }); await page.goto("/"); await page.evaluate(() => document.fonts.ready);
  const cdp = await context.newCDPSession(page); await cdp.send("DOM.enable"); await cdp.send("CSS.enable");
  const { root } = await cdp.send("DOM.getDocument");
  for (const selector of ["h1", "h1 + div p"]) {
    const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector });
    const { fonts } = await cdp.send("CSS.getPlatformFontsForNode", { nodeId });
    expect(fonts.length).toBeGreaterThan(0); expect.soft(fonts.filter((f) => !f.familyName.startsWith("IBM Plex")).map((f) => `${f.familyName}: ${f.glyphCount}`), selector).toEqual([]);
  }
});

for (const theme of ["light", "dark"]) test(`accessibility: account pages, ${theme}`, async ({ browser }) => {
  const { page, post } = await owner(browser, { theme }), out = await visitor(browser, { theme }); await post("/teams", { name: "Legal" }); await post("/invitations", { email: "a@example.test", role: "viewer" });
  for (const [p, path] of [[out, "/sign-in"], [out, "/sign-up"], ...SETTINGS.map((s) => [page, s] as const)] as const) {
    await p.goto(path, { waitUntil: "networkidle" });
    const { violations } = await new AxeBuilder({ page: p }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect.soft(violations.map((v) => `${path} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]);
  }
});
