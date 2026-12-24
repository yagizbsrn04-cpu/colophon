"use client";
import { Languages, SunMoon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { LOCALES, NATIVE_NAMES } from "@/lib/locales";
import { savePreference, THEMES, type PreferenceName, type Theme } from "@/lib/preferences";
import { IconButton } from "../ui/button";
import { Menu, MenuChoice, MenuItem, MenuLine } from "../ui/overlay";

export const languageOptions = LOCALES.map((l) => ({ value: l, label: NATIVE_NAMES[l], lang: l }));
export function usePreferences() {
  const router = useRouter();
  return (name: PreferenceName, value: string) => { savePreference(name, value); router.refresh(); };
}
export function Preferences({ theme }: { theme: Theme }) {
  const t = useTranslations("prefs"), look = useTranslations("look"), router = useRouter(), locale = useLocale(), set = usePreferences();
  return (
    <>
      <Menu trigger={<IconButton label={t("language")}><Languages size={16} /></IconButton>}><MenuChoice value={locale} onChange={(v) => set("locale", v)} options={languageOptions} /></Menu>
      <Menu trigger={<IconButton label={t("theme")}><SunMoon size={16} /></IconButton>}><MenuChoice value={theme} onChange={(v) => set("theme", v)} options={THEMES.map((v) => ({ value: v, label: t(v) }))} /><MenuLine /><MenuItem onSelect={() => router.push("/design")}><span className="w-4" />{look("title")}</MenuItem></Menu>
    </>
  );
}
