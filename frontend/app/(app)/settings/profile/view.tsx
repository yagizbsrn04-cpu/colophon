"use client";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useChecks } from "@/components/auth/checks";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { useToast } from "@/components/ui/providers";
import { api, type Schemas } from "@/lib/api";
import { useLocalTime } from "@/lib/use-local-time";
import { useResource } from "@/lib/use-resource";
import { Loaded, row, SettingsSection, useChange, type SettingsProps } from "../shared";

/** Names the browser and system from the user agent; anything unknown is shown as it came. */
const device = (agent: string | null) => {
  if (!agent) return "?";
  const browser = /Edg\//.test(agent) ? "Edge" : /OPR\//.test(agent) ? "Opera" : /Firefox\//.test(agent) ? "Firefox" : /Chrome\//.test(agent) ? "Chrome" : /Safari\//.test(agent) ? "Safari" : null;
  const system = /Windows/.test(agent) ? "Windows" : /Android/.test(agent) ? "Android" : /iPhone|iPad/.test(agent) ? "iOS" : /Mac OS/.test(agent) ? "macOS" : /Linux/.test(agent) ? "Linux" : null;
  return browser ? [browser, system].filter(Boolean).join(", ") : agent.slice(0, 60);
};
export function Profile({ me }: SettingsProps) {
  const t = useTranslations(), when = useLocalTime(), checks = useChecks(), router = useRouter(), toast = useToast(), sessions = useResource<Schemas["SessionOut"][]>("/me/sessions"), change = useChange(sessions.reload);
  return (
    <>
      <SettingsSection title={t("settings.profile")}><Form className="grid max-w-md gap-5" submit={t("gallery.save")} check={checks("name")} onSubmit={async ({ name }) => { await api("PATCH", "/me", { name }); toast(t("common.saved")); router.refresh(); }}>
        {(errors) => <><TextField key={me.name} label={t("auth.name")} name="name" autoComplete="name" defaultValue={me.name} error={errors.name} maxLength={100} /><p className="text-muted wrap-anywhere"><bdi>{me.email}</bdi></p></>}</Form></SettingsSection>
      <SettingsSection title={t("profile.change")}><Form className="grid max-w-md gap-5" submit={t("profile.change")} check={checks("current", "new")} onSubmit={async (d) => { await api("POST", "/me/password", { current: d.current, new: d.new }); toast(t("profile.changed")); sessions.reload(); }}>
        {(errors) => <><TextField label={t("profile.current")} name="current" type="password" autoComplete="current-password" error={errors.current} dir="ltr" /><TextField label={t("profile.new")} name="new" type="password" autoComplete="new-password" hint={t("auth.passwordRule")} error={errors.new} maxLength={128} dir="ltr" /></>}</Form></SettingsSection>
      <SettingsSection title={t("profile.devices")} action={(sessions.data?.length ?? 0) > 1 ? <Button onClick={() => change(() => api("DELETE", "/me/sessions"))}>{t("profile.signOutOthers")}</Button> : null}><Loaded from={sessions}>{(all) => (
        <ul className="border-t border-line">{all.map((s) => <li key={s.id} className={row}><bdi className="min-w-0 flex-1 basis-40">{device(s.user_agent)}</bdi><span className="text-muted">{s.current ? t("profile.thisDevice") : t("profile.lastSeen", { time: when(s.last_seen_at) })}</span></li>)}</ul>)}</Loaded></SettingsSection>
    </>
  );
}
