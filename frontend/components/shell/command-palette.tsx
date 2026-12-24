"use client";
import { Command } from "cmdk";
import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Dialog } from "radix-ui";
import { useState } from "react";
import { THEMES } from "@/lib/preferences";
import { useReturnFocus } from "../ui/return-focus";
import { NAVIGATION } from "./navigation";
import { languageOptions, usePreferences } from "./preferences";

const group = "[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pt-3 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-12 [&_[cmdk-group-heading]]:text-muted";
const item = "flex min-h-9 cursor-pointer items-center gap-3 rounded-control px-3 data-[selected=true]:bg-raised";
export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const t = useTranslations(), router = useRouter(), set = usePreferences(), focus = useReturnFocus(), [query, setQuery] = useState(""), wanted = query.trim();
  const run = (action: () => void) => () => { onOpenChange(false); setQuery(""); action(); };
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fade-in fixed inset-0 z-40 bg-scrim" />
        <Dialog.Content {...focus} aria-describedby={undefined} className="fade-in fixed inset-x-4 top-[12vh] z-50 mx-auto max-w-xl overflow-hidden rounded-float border border-line bg-surface shadow-float">
          <Dialog.Title className="sr-only">{t("nav.search")}</Dialog.Title>
          <Command label={t("nav.search")}>
            <div className="flex items-center gap-3 border-b border-line px-4 text-muted"><Search size={16} aria-hidden /><Command.Input value={query} onValueChange={setQuery} maxLength={500} placeholder={t("nav.search")} className="h-12 flex-1 bg-transparent text-16 text-ink outline-none placeholder:text-muted" /></div>
            <Command.List className="max-h-[50vh] overflow-y-auto p-1.5">
              {wanted ? null : <Command.Empty className="px-3 py-6 text-muted">{t("common.noResultsBody")}</Command.Empty>}
              <Command.Group heading={t("nav.label")} className={group}>
                {NAVIGATION.map(({ key, href, icon: Icon }) => <Command.Item key={key} onSelect={run(() => router.push(href))} className={item}><Icon size={16} aria-hidden className="text-muted" />{t(`nav.${key}`)}</Command.Item>)}
              </Command.Group>
              {wanted ? <Command.Group forceMount><Command.Item forceMount value="search documents" onSelect={run(() => router.push(`/search?q=${encodeURIComponent(wanted)}`))} className={item}><Search size={16} aria-hidden className="shrink-0 text-muted" /><span className="wrap-anywhere">{t("search.go", { query: wanted })}</span></Command.Item></Command.Group> : null}
              <Command.Group heading={t("prefs.theme")} className={group}>
                {THEMES.map((v) => <Command.Item key={v} value={`theme ${t(`prefs.${v}`)}`} onSelect={run(() => set("theme", v))} className={item}>{t(`prefs.${v}`)}</Command.Item>)}
              </Command.Group>
              <Command.Group heading={t("look.title")} className={group}><Command.Item onSelect={run(() => router.push("/design"))} className={item}>{t("gallery.title")}</Command.Item></Command.Group>
              <Command.Group heading={t("prefs.language")} className={group}>
                {languageOptions.map((l) => <Command.Item key={l.value} value={`language ${l.label}`} onSelect={run(() => set("locale", l.value))} lang={l.lang} className={item}>{l.label}</Command.Item>)}
              </Command.Group>
            </Command.List>
          </Command>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
