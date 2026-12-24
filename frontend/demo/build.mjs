/** Builds the interface with sample content as plain files, for GitHub Pages: one build per language, merged into demo/site.
 *  A static host has no server, so everything that needs one (accounts, the API, cookies on the server) is taken out of a copy. The app itself stays as it is.
 *  Usage: node demo/build.mjs [language ...]   DEMO_BASE is the path of the site, /colophon by default. */
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
const root = path.resolve(import.meta.dirname, ".."), copy = path.join(root, ".demo"), site = path.join(root, "demo/site");
const base = (process.env.DEMO_BASE ?? "/colophon").replace(/\/$/, ""), all = readdirSync(path.join(root, "messages")).map((f) => f.replace(".json", ""));
const locales = process.argv.length > 2 ? process.argv.slice(2) : all, next = createRequire(import.meta.url).resolve("next/dist/bin/next");
const write = (f, text) => writeFileSync(path.join(copy, f), text);
/** Fails loudly when the app has changed and a replacement no longer fits. */
const edit = (f, ...pairs) => write(f, pairs.reduce((s, [from, to]) => { if (s.split(from).length !== 2) throw new Error(`${f}: expected once: ${from}`); return s.replace(from, () => to); }, readFileSync(path.join(copy, f), "utf8")));

rmSync(copy, { recursive: true, force: true }); rmSync(site, { recursive: true, force: true }); mkdirSync(copy); mkdirSync(site, { recursive: true });
for (const f of ["app", "components", "lib", "messages", "samples", "public", "tsconfig.json", "postcss.config.mjs"]) if (existsSync(path.join(root, f))) cpSync(path.join(root, f), path.join(copy, f), { recursive: true });
for (const f of ["app/api", "app/healthz", "app/invite", "app/sign-in", "app/sign-up", "app/design", "app/(app)/knowledge/[id]"]) rmSync(path.join(copy, f), { recursive: true });
write("package.json", '{ "private": true, "type": "module" }');
write("next.config.ts", `import createNextIntlPlugin from "next-intl/plugin";
export default createNextIntlPlugin("./lib/i18n.ts")({ output: "export", trailingSlash: true, basePath: process.env.NEXT_PUBLIC_DEMO_BASE + "/" + process.env.DEMO_LOCALE, assetPrefix: process.env.NEXT_PUBLIC_DEMO_BASE, turbopack: { root: ${JSON.stringify(root)} } });`);
write("lib/i18n.ts", `import { getRequestConfig } from "next-intl/server";
export default getRequestConfig(async () => { const locale = process.env.DEMO_LOCALE!; return { locale, timeZone: "UTC", messages: (await import(\`../messages/\${locale}.json\`)).default }; });`);
write("lib/look.ts", 'import { DEFAULT_LOOK } from "./preferences";\nexport const getLook = async () => DEFAULT_LOOK;');
write("lib/session.ts", `import type { Schemas } from "./api";
export type Organization = Schemas["OrganizationOut"];
export type Viewer = { kind: "preview" } | { kind: "unconnected" } | { kind: "signed-out" } | { kind: "unavailable" } | { kind: "signed-in"; me: Schemas["Me"]; org: Organization | null };
export const getViewer = async (): Promise<Viewer> => ({ kind: "preview" });`);
// The language is part of the address here, and the theme is set before the page is painted.
edit("app/layout.tsx", ["<html lang", "<html suppressHydrationWarning lang"], ["      <body>", '      <head><script dangerouslySetInnerHTML={{ __html: `try{var t=localStorage.getItem("colophon-theme");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}catch{}` }} /></head>\n      <body>']);
edit("components/shell/preferences.tsx",
  ['import { savePreference, THEMES,', 'import { useSyncExternalStore } from "react";\nimport { THEMES,'],
  ['import { useRouter } from "next/navigation";', 'import { usePathname } from "next/navigation";'],
  ["  const router = useRouter();\n  return (name: PreferenceName, value: string) => { savePreference(name, value); router.refresh(); };", `  const path = usePathname();
  return (name: PreferenceName, value: string) => {
    try { localStorage.setItem("colophon-" + name, value); } catch { /* the choice then lasts for this page only */ }
    if (name === "locale") window.location.assign(process.env.NEXT_PUBLIC_DEMO_BASE + "/" + value + path);
    if (name === "theme") { const d = document.documentElement.dataset; if (value === "system") delete d.theme; else d.theme = value; window.dispatchEvent(new Event("colophon-theme")); }
  };`],
  ["export function Preferences({ theme }: { theme: Theme }) {", `const watch = (f: () => void) => { window.addEventListener("colophon-theme", f); return () => window.removeEventListener("colophon-theme", f); };
export function Preferences({ theme: initial }: { theme: Theme }) {
  const theme = useSyncExternalStore(watch, () => (document.documentElement.dataset.theme as Theme | undefined) ?? "system", () => initial);`],
  [' look = useTranslations("look"), router = useRouter(),', ""],
  ['<MenuLine /><MenuItem onSelect={() => router.push("/design")}><span className="w-4" />{look("title")}</MenuItem>', ""],
  ["import { Menu, MenuChoice, MenuItem, MenuLine }", "import { Menu, MenuChoice }"]);
const palette = readFileSync(path.join(copy, "components/shell/command-palette.tsx"), "utf8").match(/<Command\.Group heading=\{t\("look\.title"\)\}.*?<\/Command\.Group>/s);
if (!palette) throw new Error("command palette: no link to the design page"); edit("components/shell/command-palette.tsx", [palette[0], ""]);
edit("app/page.tsx", ['<Link href="/sign-in" className={buttonClass(preview ? "secondary" : "primary")}>{t("auth.title")}</Link>', '<a href="https://github.com/yagizbsrn04-cpu/colophon" className={buttonClass("secondary")}>GitHub</a>']);

for (const locale of locales) {
  if (!all.includes(locale)) throw new Error(`unknown language ${locale}`);
  console.log(`== ${locale}`); rmSync(path.join(copy, ".next"), { recursive: true, force: true }); rmSync(path.join(copy, "out"), { recursive: true, force: true });
  const r = spawnSync(process.execPath, [next, "build"], { cwd: copy, stdio: ["ignore", "pipe", "pipe"], encoding: "utf8", env: { ...process.env, DEMO_LOCALE: locale, NEXT_PUBLIC_DEMO_BASE: base, DESIGN_PREVIEW: "1", NEXT_TELEMETRY_DISABLED: "1" } });
  if (r.status !== 0) { console.error(r.stdout, r.stderr); process.exit(1); }
  cpSync(path.join(copy, "out/_next"), path.join(site, "_next"), { recursive: true }); rmSync(path.join(copy, "out/_next"), { recursive: true });
  cpSync(path.join(copy, "out"), path.join(site, locale), { recursive: true });
}
// The front door: the language chosen before, else the one of the browser, else English.
const door = `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Colophon</title><script>
var all=${JSON.stringify(locales)},saved=null;try{saved=localStorage.getItem("colophon-locale")}catch(e){}
var pick=[saved].concat((navigator.languages||[]).map(function(l){return l.split("-")[0].toLowerCase()})).find(function(l){return all.indexOf(l)>=0});
location.replace(${JSON.stringify(base)}+"/"+(pick||${JSON.stringify(locales.includes("en") ? "en" : locales[0])})+"/")</script><ul>${locales.map((l) => `<li><a href="${base}/${l}/">${l}</a>`).join("")}</ul></html>`;
writeFileSync(path.join(site, "index.html"), door); writeFileSync(path.join(site, "404.html"), door); writeFileSync(path.join(site, ".nojekyll"), "");
rmSync(copy, { recursive: true, force: true }); console.log("demo/site is ready");
