import { readdirSync, readFileSync } from "node:fs";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import { directionOf, joinFacts, LOCALES, resolveLocale } from "@/lib/locales";
import { DEFAULT_LOOK, parseLook } from "@/lib/preferences";

type Tree = { [k: string]: string | Tree };
const load = (l: string) => JSON.parse(readFileSync(`messages/${l}.json`, "utf8")) as Tree;
const flat = (t: Tree, p = ""): Record<string, string> => Object.fromEntries(Object.entries(t).flatMap(([k, v]) => (typeof v === "string" ? [[p + k, v]] : Object.entries(flat(v, `${p}${k}.`)))));
const names = (s: string) => [...new Set([...s.matchAll(/\{(\w+)[,}]/g)].map((m) => m[1] ?? ""))].sort();
const ARGS = { pages: "2, 5", from: 1, to: 2, name: "X", phase: 5, n: 2, verdict: "Y", count: 3, minutes: 4, org: "O", email: "E", role: "R", time: "T", query: "Q", percent: 41, queries: "Z", done: 1, all: 5, value: "V", account: "A" };
const english = flat(load("en"));

describe("message files", () => {
  it("exist for every supported language and no other", () => expect(readdirSync("messages").sort()).toEqual(LOCALES.map((l) => `${l}.json`).sort()));
  it.each(LOCALES)("%s has every key, the same placeholders and valid syntax", (l) => {
    const m = flat(load(l));
    expect(Object.keys(m).sort()).toEqual(Object.keys(english).sort());
    const t = createTranslator({ locale: l, messages: load(l), onError: (e) => { throw e; } }) as unknown as (k: string, v: object) => string;
    for (const [k, v] of Object.entries(m)) {
      expect(v.trim(), k).not.toBe("");
      expect(names(v).filter((n) => n in ARGS), k).toEqual(names(english[k] ?? "").filter((n) => n in ARGS));
      expect(t(k, ARGS)).not.toContain("{");
    }
  });
  it.each(LOCALES)("%s defines every plural form its grammar needs", (l) => {
    const needed = new Intl.PluralRules(l).resolvedOptions().pluralCategories;
    for (const c of needed) expect(flat(load(l))["knowledge.count"], c).toContain(`${c} {`);
  });
});
describe("sample content", () => {
  it.each(LOCALES)("%s has every text, translated", async (l) => {
    const read = (x: string) => JSON.parse(readFileSync(`samples/text/${x}.json`, "utf8")) as Record<string, string>, en = read("en"), mine = read(l);
    expect(Object.keys(mine)).toEqual(Object.keys(en));
    if (l !== "en") for (const [k, v] of Object.entries(mine)) expect(v, k).not.toBe(en[k]);
  });
});
describe("appearance", () => {
  it("ignores unknown cookie values", () => expect(parseLook((n) => (n === "accent" ? '"><script>' : n === "corners" ? "round" : undefined))).toEqual({ ...DEFAULT_LOOK, corners: "round" }));
});
describe("facts in one line", () => { it("always have a separator", () => { expect(joinFacts("tr", ["Sayfa 12", "Almanca"])).toBe("Sayfa 12, Almanca"); expect(joinFacts("ru", ["Страница 12", "немецкий"])).toBe("Страница 12, немецкий"); expect(joinFacts("ar", ["a", "b"])).toBe("a، b"); }); });
describe("language choice", () => {
  it("prefers the saved language", () => expect(resolveLocale("pl", "de")).toBe("pl"));
  it("ignores an unknown saved value", () => expect(resolveLocale("../../etc", "de-AT,de;q=0.9")).toBe("de"));
  it("respects quality values", () => expect(resolveLocale(undefined, "it;q=0.9, fr;q=0.4, uk;q=0.8")).toBe("uk"));
  it("falls back to English", () => { expect(resolveLocale(undefined, null)).toBe("en"); expect(resolveLocale(undefined, "it, ko")).toBe("en"); });
  it("only Arabic is right to left", () => expect(LOCALES.filter((l) => directionOf(l) === "rtl")).toEqual(["ar"]));
});
