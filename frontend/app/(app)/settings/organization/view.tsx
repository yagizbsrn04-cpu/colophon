"use client";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useChecks } from "@/components/auth/checks";
import { TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { useToast } from "@/components/ui/providers";
import { api } from "@/lib/api";
import { SettingsSection, type SettingsProps } from "../shared";
export function Organization({ org }: SettingsProps) {
  const t = useTranslations(), checks = useChecks(), router = useRouter(), toast = useToast();
  return <SettingsSection title={t("settings.organization")}><Form className="grid max-w-md gap-5" submit={t("gallery.save")} check={checks("organization")} onSubmit={async (d) => { await api("PATCH", `/orgs/${org.id}`, { name: d.organization }); toast(t("common.saved")); router.refresh(); }}>{(errors) => <TextField key={org.name} label={t("auth.organization")} name="organization" defaultValue={org.name} error={errors.organization} maxLength={100} />}</Form></SettingsSection>;
}
