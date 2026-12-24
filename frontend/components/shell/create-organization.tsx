"use client";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, type Schemas } from "@/lib/api";
import { savePreference } from "@/lib/preferences";
import { useChecks } from "../auth/checks";
import { TextField } from "../ui/field";
import { Form } from "../ui/form";
export function CreateOrganization() {
  const t = useTranslations(), checks = useChecks(), router = useRouter();
  return (
    <div className="grid max-w-md gap-6 px-5 py-12 md:px-10 md:py-20"><p>{t("org.none")}</p>
      <Form submit={t("org.create")} check={checks("organization")} onSubmit={async (d) => { savePreference("org", (await api<Schemas["Joined"]>("POST", "/orgs", { name: d.organization })).organization_id); router.refresh(); }}>
        {(errors) => <TextField label={t("auth.organization")} name="organization" error={errors.organization} maxLength={100} />}
      </Form></div>
  );
}
