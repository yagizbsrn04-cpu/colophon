"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useChecks } from "@/components/auth/checks";
import { TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { api } from "@/lib/api";

/** `email` fixes the address, for a person who follows an invitation. */
export function SignInForm({ connected, email, onDone }: { connected: boolean; email?: string; onDone?: () => Promise<void> }) {
  const t = useTranslations("auth"), checks = useChecks(), router = useRouter();
  if (!connected) return <p className="border-s-2 border-partial ps-3">{t("unavailable")}</p>;
  return (
    <div className="grid gap-6">
      <Form wide submit={t("title")} check={checks("email", "password")} onSubmit={async ({ email: address, password }) => {
        await api("POST", "/auth/sign-in", { email: address, password });
        if (onDone) await onDone(); else { router.push("/home"); router.refresh(); }
      }}>
        {(errors) => <>
          <TextField label={t("email")} name="email" type="email" autoComplete="username" error={errors.email} defaultValue={email} readOnly={!!email} dir="ltr" />
          <TextField label={t("password")} name="password" type="password" autoComplete="current-password" error={errors.password} dir="ltr" />
        </>}
      </Form>
      {email ? null : <Link href="/sign-up" className="text-accent underline underline-offset-4">{t("noAccount")}</Link>}
    </div>
  );
}
