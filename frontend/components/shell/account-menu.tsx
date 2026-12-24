"use client";
import { Building2, Check, LogOut, User } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, type Schemas } from "@/lib/api";
import { savePreference } from "@/lib/preferences";
import { useProblem } from "@/lib/use-problem";
import { Menu, MenuItem, MenuLine } from "../ui/overlay";
import { useToast } from "../ui/providers";

export type Account = { me: Schemas["Me"]; org: Schemas["OrganizationOut"] | null };
export function AccountMenu({ me, org }: Account) {
  const t = useTranslations(), router = useRouter(), toast = useToast(), explain = useProblem();
  const signOut = () => void api("POST", "/auth/sign-out").then(() => { router.push("/sign-in"); router.refresh(); }, (e: unknown) => toast(explain(e)));
  return (
    <Menu align="start" trigger={
      <button type="button" className="flex min-h-11 w-full min-w-0 items-center gap-3 rounded-control px-1.5 text-start hover:bg-raised md:max-xl:justify-center">
        <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-full bg-accent-wash text-13 font-semibold text-accent">{[...me.name][0]?.toLocaleUpperCase()}</span>
        <span className="min-w-0 md:sr-only xl:not-sr-only xl:min-w-0"><span className="block truncate font-medium">{me.name}</span><span className="block truncate text-12 text-muted">{org?.name ?? me.email}</span></span>
      </button>}>
      {me.organizations.length > 1 ? <>{me.organizations.map((o) => <MenuItem key={o.id} onSelect={() => { savePreference("org", o.id); router.refresh(); }}><span className="w-4 text-accent">{o.id === org?.id ? <Check size={14} /> : <Building2 size={14} className="text-muted" />}</span>{o.name}</MenuItem>)}<MenuLine /></> : null}
      <MenuItem onSelect={() => router.push("/settings/profile")}><User size={14} />{t("settings.profile")}</MenuItem>
      <MenuItem onSelect={signOut}><LogOut size={14} />{t("auth.signOut")}</MenuItem>
    </Menu>
  );
}
