"use client";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useChecks } from "@/components/auth/checks";
import { Button } from "@/components/ui/button";
import { Select, TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { api, type RoleName, type Schemas } from "@/lib/api";
import { useResource } from "@/lib/use-resource";
import { Confirm, isAdmin, Loaded, row, SecretOnce, SettingsSection, useChange, type SettingsProps } from "../shared";

const ROLES = ["viewer", "editor", "admin", "owner"] as const;
export function Members({ me, org }: SettingsProps) {
  const t = useTranslations(), router = useRouter(), members = useResource<Schemas["MemberOut"][]>(`/orgs/${org.id}/members`), change = useChange(() => { members.reload(); router.refresh(); });
  const [removing, setRemoving] = useState<Schemas["MemberOut"] | null>(null);
  const roles = ROLES.filter((r) => r !== "owner" || org.role === "owner").map((r) => ({ value: r, label: t(`role.${r}`) }));
  return (
    <>
      {isAdmin(org) ? <Invitations org={org} /> : null}
      <SettingsSection title={t("settings.members")}><Loaded from={members}>{(all) => (
        <ul className="border-t border-line">{all.map((m) => {
          const mine = m.user_id === me.id, editable = isAdmin(org) && (m.role !== "owner" || org.role === "owner");
          return (
            <li key={m.user_id} className={row}>
              <div className="min-w-0 flex-1 basis-48"><p className="font-medium wrap-anywhere"><bdi>{m.name}</bdi>{mine ? <span className="font-normal text-muted"> ({t("members.you")})</span> : null}</p><p className="text-13 text-muted wrap-anywhere"><bdi>{m.email}</bdi></p></div>
              {editable ? <Select label={`${t("role.label")}: ${m.name}`} value={m.role} options={roles} onChange={(role) => change(() => api("PATCH", `/orgs/${org.id}/members/${m.user_id}`, { role: role as RoleName }))} /> : <span>{t(`role.${m.role}`)}</span>}
              {editable || mine ? <Button variant="quiet" onClick={() => setRemoving(m)}>{t("members.remove")}</Button> : null}
            </li>);
        })}</ul>)}</Loaded></SettingsSection>
      {removing ? <Confirm title={t("members.removeTitle", { name: removing.name })} body={t("members.removeBody")} action={t("members.remove")} onClose={() => setRemoving(null)} onConfirm={() => change(() => api("DELETE", `/orgs/${org.id}/members/${removing.user_id}`))} /> : null}
    </>
  );
}
function Invitations({ org }: Pick<SettingsProps, "org">) {
  const t = useTranslations(), checks = useChecks(), invitations = useResource<Schemas["InvitationOut"][]>(`/orgs/${org.id}/invitations`), change = useChange(invitations.reload);
  const [role, setRole] = useState("viewer"), [link, setLink] = useState<string | null>(null);
  return (
    <SettingsSection title={t("members.invite")}>
      {link ? <SecretOnce note={t("members.linkNote")} value={link} onClose={() => setLink(null)} /> : null}
      <Form className="mb-6 flex flex-wrap items-end gap-3" submit={t("members.invite")} check={checks("email")} onSubmit={async ({ email }) => {
        const made = await api<Schemas["InvitationCreated"]>("POST", `/orgs/${org.id}/invitations`, { email, role });
        setLink(`${window.location.origin}/invite#${made.token}`); invitations.reload();
      }}>{(errors) => <><div className="min-w-56 flex-1"><TextField label={t("auth.email")} name="email" type="email" autoComplete="off" error={errors.email} dir="ltr" /></div><Select label={t("role.label")} value={role} onChange={setRole} options={(["viewer", "editor", "admin"] as const).map((r) => ({ value: r, label: t(`role.${r}`) }))} /></>}</Form>
      <Loaded from={invitations}>{(all) => all.length === 0 ? null : <><h3 className="text-13 text-muted">{t("members.pending")}</h3><ul>{all.map((i) => <li key={i.id} className={row}><bdi className="min-w-0 flex-1 basis-48 wrap-anywhere">{i.email}</bdi><span>{t(`role.${i.role}`)}</span><Button variant="quiet" onClick={() => change(() => api("DELETE", `/orgs/${org.id}/invitations/${i.id}`))}>{t("members.revoke")}</Button></li>)}</ul></>}</Loaded>
    </SettingsSection>
  );
}
