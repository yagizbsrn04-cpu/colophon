"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useChecks } from "@/components/auth/checks";
import { TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { api } from "@/lib/api";
export function SignUpForm() {
  const t = useTranslations("auth"), checks = useChecks(), router = useRouter();
  return (
    <div className="grid gap-6">
      <Form wide submit={t("signUp")} check={checks("name", "organization", "email", "new")} onSubmit={async (d) => {
        await api("POST", "/auth/sign-up", { name: d.name, organization: d.organization, email: d.email, password: d.new });
        router.push("/home"); router.refresh();
      }}>
        {(errors) => <>
          <TextField label={t("name")} name="name" autoComplete="name" error={errors.name} maxLength={100} />
          <TextField label={t("organization")} name="organization" autoComplete="organization" error={errors.organization} maxLength={100} />
          <TextField label={t("email")} name="email" type="email" autoComplete="username" error={errors.email} dir="ltr" />
          <TextField label={t("password")} name="new" type="password" autoComplete="new-password" hint={t("passwordRule")} error={errors.new} maxLength={128} dir="ltr" />
        </>}
      </Form>
      <Link href="/sign-in" className="text-accent underline underline-offset-4">{t("haveAccount")}</Link>
    </div>
  );
}
