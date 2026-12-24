"use client";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { SignInForm } from "@/app/sign-in/form";
import { useChecks } from "@/components/auth/checks";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { SkeletonRows } from "@/components/ui/states";
import { api, type Schemas } from "@/lib/api";
import { savePreference } from "@/lib/preferences";
import { useProblem } from "@/lib/use-problem";

/** The token stands after # in the address, so it never reaches a server log or another website. */
export function Invitation({ signedInAs }: { signedInAs: string | null }) {
  const t = useTranslations(), explain = useProblem(), checks = useChecks(), router = useRouter();
  const [token, setToken] = useState(""), [invitation, setInvitation] = useState<Schemas["InvitationPreview"] | null>(null), [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    const found = window.location.hash.slice(1);
    api<Schemas["InvitationPreview"]>("POST", "/invitations/preview", { token: found.padEnd(20, "-") }).then((i) => { setToken(found); setInvitation(i); }, (e: unknown) => setFailure(explain(e)));
  }, [explain]);
  const enter = useCallback((joined: Schemas["Joined"]) => { savePreference("org", joined.organization_id); router.push("/home"); router.refresh(); }, [router]);
  const accept = async () => { try { enter(await api<Schemas["Joined"]>("POST", "/invitations/accept", { token })); } catch (e) { setFailure(explain(e)); } };
  if (failure) return <p role="alert" className="border-s-2 border-unsupported ps-3">{failure}</p>;
  if (!invitation) return <SkeletonRows rows={3} label={t("states.loading")} />;
  const { organization, email, role, has_account } = invitation;
  return (
    <div className="grid gap-6">
      <div><p className="text-20 font-semibold wrap-anywhere">{t("auth.join", { org: organization })}</p><p className="mt-2 text-muted wrap-anywhere">{t("auth.invited", { email, role: t(`role.${role}`) })}</p></div>
      {signedInAs && signedInAs.toLowerCase() !== email.toLowerCase() ? (
        <><p className="border-s-2 border-partial ps-3 wrap-anywhere">{t("auth.wrongAccount", { email })}</p><div><Button onClick={() => void api("POST", "/auth/sign-out").then(() => router.refresh(), (e: unknown) => setFailure(explain(e)))}>{t("auth.signOut")}</Button></div></>
      ) : signedInAs ? <Button variant="primary" className="min-h-10" onClick={() => void accept()}>{t("auth.accept")}</Button>
        : has_account ? <SignInForm connected email={email} onDone={accept} />
        : <Form wide submit={t("auth.accept")} check={checks("name", "new")} onSubmit={async (d) => enter(await api<Schemas["Joined"]>("POST", "/invitations/join", { token, name: d.name, password: d.new }))}>
            {(errors) => <><TextField label={t("auth.name")} name="name" autoComplete="name" error={errors.name} maxLength={100} /><TextField label={t("auth.password")} name="new" type="password" autoComplete="new-password" hint={t("auth.passwordRule")} error={errors.new} maxLength={128} dir="ltr" /></>}
          </Form>}
    </div>
  );
}
