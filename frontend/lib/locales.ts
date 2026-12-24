export const LOCALES = ["en", "pl", "ru", "zh", "de", "fr", "es", "ar", "hi", "bg", "uk", "ja", "tr"] as const;
export type Locale = (typeof LOCALES)[number];
export const NATIVE_NAMES: Record<Locale, string> = {
  en: "English", pl: "Polski", ru: "Русский", zh: "简体中文", de: "Deutsch", fr: "Français", es: "Español",
  ar: "العربية", hi: "हिन्दी", bg: "Български", uk: "Українська", ja: "日本語", tr: "Türkçe",
};
export const isLocale = (v: string | undefined): v is Locale => LOCALES.includes(v as Locale);
export const directionOf = (l: string) => (l === "ar" ? "rtl" : "ltr");

const SEPARATORS: Partial<Record<Locale, string>> = { ar: "، ", zh: "，", ja: "、" };
/** Joins short facts in one line. Intl.ListFormat leaves out the comma in several of our languages. */
export const joinFacts = (locale: string, parts: string[]) => parts.join(SEPARATORS[locale as Locale] ?? ", ");

/** Picks the saved locale, else the best match from Accept-Language, else English. */
export function resolveLocale(saved: string | undefined, acceptLanguage: string | null): Locale {
  if (isLocale(saved)) return saved;
  const wanted = (acceptLanguage ?? "")
    .split(",")
    .map((part) => {
      const [tag = "", q] = part.trim().split(";q=");
      return { base: tag.split("-")[0]?.toLowerCase(), q: q === undefined ? 1 : Number(q) || 0 };
    })
    .filter((w) => w.q > 0)
    .sort((a, b) => b.q - a.q);
  for (const w of wanted) if (isLocale(w.base)) return w.base;
  return "en";
}
