"use client";
import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
const PAGES = [["members", false], ["teams", false], ["organization", true], ["keys", false], ["audit", true], ["system", true], ["profile", false]] as const;
export const settingsPath = (key: string) => `/settings/${key === "keys" ? "api-keys" : key}`;
export function SettingsNavigation({ admin }: { admin: boolean }) {
  const t = useTranslations("settings"), nav = useTranslations("nav"), path = usePathname();
  return (
    <nav aria-label={nav("settings")}><ul className="flex flex-wrap gap-1 xl:grid">
      {PAGES.filter(([, adminOnly]) => admin || !adminOnly).map(([key]) => { const href = settingsPath(key), active = path === href; return (
        <li key={key}><Link href={href} aria-current={active ? "page" : undefined} className={clsx("flex min-h-8 items-center rounded-control px-2.5 pointer-coarse:min-h-11", active ? "bg-raised font-medium" : "text-muted hover:bg-raised hover:text-ink")}>{t(key)}</Link></li>); })}
    </ul></nav>
  );
}
