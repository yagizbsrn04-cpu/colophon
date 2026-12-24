"use client";
import clsx from "clsx";
import { Menu as MenuIcon, Search } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";
import type { Theme } from "@/lib/preferences";
import { useMedia } from "@/lib/use-media";
import { IconButton } from "../ui/button";
import { Sheet } from "../ui/overlay";
import { Tip } from "../ui/tooltip";
import { AccountMenu, type Account } from "./account-menu";
import { Brand } from "./brand";
import { CommandPalette } from "./command-palette";
import { NAVIGATION } from "./navigation";
import { Preferences } from "./preferences";

function NavLinks({ rail, onNavigate }: { rail?: boolean; onNavigate?: () => void }) {
  const t = useTranslations("nav"), path = usePathname(), narrow = useMedia("(max-width: 1199px)");
  return (
    <ul className="grid gap-0.5">
      {NAVIGATION.map(({ key, href, icon: Icon }) => {
        const active = path === href || path.startsWith(`${href}/`);
        const link = (
          <Link href={href} onClick={onNavigate} aria-current={active ? "page" : undefined}
            className={clsx("relative flex min-h-9 items-center gap-3 rounded-control px-2.5 transition-colors duration-[120ms] pointer-coarse:min-h-11", active ? "bg-raised font-medium text-ink" : "text-muted hover:bg-raised hover:text-ink", rail && "md:max-xl:justify-center")}>
            {active ? <span aria-hidden className="absolute inset-y-2 -start-3 w-[3px] bg-accent" /> : null}
            <Icon size={16} strokeWidth={1.75} aria-hidden className="shrink-0" /><span className={rail ? "md:sr-only xl:not-sr-only" : undefined}>{t(key)}</span>
          </Link>
        );
        return <li key={key}>{rail && narrow ? <Tip label={t(key)} side="right">{link}</Tip> : link}</li>;
      })}
    </ul>
  );
}

export function AppShell({ theme, preview, account, children }: { theme: Theme; preview: boolean; account: Account | null; children: ReactNode }) {
  const t = useTranslations();
  const [menu, setMenu] = useState(false), [palette, setPalette] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((v) => !v); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className="flex min-h-dvh flex-col md:grid md:grid-cols-[3.75rem_minmax(0,1fr)] xl:grid-cols-[15.5rem_minmax(0,1fr)] print:block">
      <a href="#content" className="sr-only z-50 rounded-control bg-accent-fill px-3 py-2 text-white focus:not-sr-only focus:fixed focus:start-3 focus:top-3">{t("common.skip")}</a>
      <header className="flex items-center gap-1 border-b border-line bg-surface px-3 py-1.5 md:hidden print:hidden">
        <IconButton label={t("nav.open")} onClick={() => setMenu(true)}><MenuIcon size={18} /></IconButton>
        <Link href="/home" className="me-auto flex min-h-11 items-center px-1"><Brand /></Link>
        <IconButton label={t("nav.search")} onClick={() => setPalette(true)}><Search size={18} /></IconButton>
      </header>
      <nav aria-label={t("nav.label")} className="sticky top-0 hidden h-dvh flex-col gap-4 border-e border-line bg-surface px-3 py-4 md:flex print:hidden">
        <Link href="/home" className="flex px-2.5 md:max-xl:justify-center md:max-xl:px-0"><Brand compact /></Link>
        <button type="button" onClick={() => setPalette(true)} className="flex min-h-9 items-center gap-3 rounded-control border border-line px-2.5 text-start text-muted transition-colors hover:bg-raised md:max-xl:justify-center">
          <Search size={16} aria-hidden className="shrink-0" /><span className="sr-only xl:not-sr-only xl:flex-1 xl:truncate">{t("nav.search")}</span><kbd dir="ltr" className="hidden font-mono text-12 xl:inline">Ctrl K</kbd>
        </button>
        <NavLinks rail />
        <div className="mt-auto grid gap-2"><div className="flex gap-1 md:max-xl:flex-col md:max-xl:items-center"><Preferences theme={theme} /></div>{account ? <div className="border-t border-line pt-2"><AccountMenu {...account} /></div> : null}</div>
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        {preview ? <p role="note" className="border-b border-line bg-accent-wash px-5 py-1.5 text-13 md:px-10">{t("common.preview")}</p> : null}
        <main id="content" tabIndex={-1} className="flex min-w-0 flex-1 flex-col outline-none">{children}</main>
      </div>
      <Sheet open={menu} onOpenChange={setMenu} title={t("nav.label")} side="start">
        <nav aria-label={t("nav.label")} className="p-3"><NavLinks onNavigate={() => setMenu(false)} /><div className="mt-4 flex gap-1 border-t border-line pt-3"><Preferences theme={theme} /></div>{account ? <div className="mt-3 border-t border-line pt-3"><AccountMenu {...account} /></div> : null}</nav>
      </Sheet>
      <CommandPalette open={palette} onOpenChange={setPalette} />
    </div>
  );
}
export function PageHeader({ title, note, children }: { title: string; note?: string; children?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-center gap-x-4 gap-y-3 border-b border-line px-5 py-4 md:px-10 print:hidden">
      <h1 className="text-20">{title}</h1>{note ? <p className="text-muted">{note}</p> : null}<div className="ms-auto flex flex-wrap justify-end gap-2">{children}</div>
    </header>
  );
}
