"use client";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useChecks } from "@/components/auth/checks";
import { Button, IconButton } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { Menu, MenuItem } from "@/components/ui/overlay";
import { api, type Schemas } from "@/lib/api";
import { useResource } from "@/lib/use-resource";
import { Confirm, isAdmin, Loaded, SettingsSection, useChange, type SettingsProps } from "../shared";

export function Teams({ org }: SettingsProps) {
  const t = useTranslations(), checks = useChecks(), teams = useResource<Schemas["TeamOut"][]>(`/orgs/${org.id}/teams`), members = useResource<Schemas["MemberOut"][]>(`/orgs/${org.id}/members`), change = useChange(teams.reload);
  const [removing, setRemoving] = useState<Schemas["TeamOut"] | null>(null), admin = isAdmin(org), people = members.data ?? [];
  const at = (team: string, person: string) => `/orgs/${org.id}/teams/${team}/members/${person}`;
  return (
    <SettingsSection title={t("settings.teams")}>
      {admin ? <Form className="mb-6 flex flex-wrap items-end gap-3" submit={t("teams.create")} check={checks("name")} onSubmit={async ({ name }) => { await api("POST", `/orgs/${org.id}/teams`, { name }); teams.reload(); }}>{(errors) => <div className="min-w-56 flex-1"><TextField label={t("knowledge.name")} name="name" error={errors.name} maxLength={100} /></div>}</Form> : null}
      <Loaded from={teams}>{(all) => all.length === 0 ? <p className="text-muted">{t("teams.empty")}</p> : (
        <ul className="border-t border-line">{all.map((team) => {
          const inside = people.filter((p) => team.member_ids.includes(p.user_id)), outside = people.filter((p) => !team.member_ids.includes(p.user_id));
          return (
            <li key={team.id} className="border-b border-line py-4">
              <div className="flex flex-wrap items-center gap-2"><h3 className="me-auto text-14 wrap-anywhere"><bdi>{team.name}</bdi></h3>
                {admin && outside.length ? <Menu trigger={<Button>{t("teams.add")}</Button>}>{outside.map((p) => <MenuItem key={p.user_id} onSelect={() => change(() => api("PUT", at(team.id, p.user_id)))}><bdi>{p.name}</bdi></MenuItem>)}</Menu> : null}
                {admin ? <Button variant="quiet" onClick={() => setRemoving(team)}>{t("common.delete")}</Button> : null}</div>
              {inside.length ? <ul className="mt-2 flex flex-wrap gap-2">{inside.map((p) => <li key={p.user_id} className="flex min-h-8 items-center rounded-control bg-raised ps-3 pe-1"><bdi>{p.name}</bdi>{admin ? <IconButton label={t("teams.removeFrom", { name: p.name })} onClick={() => change(() => api("DELETE", at(team.id, p.user_id)))}><X size={14} /></IconButton> : <span className="w-2" />}</li>)}</ul> : null}
            </li>);
        })}</ul>)}</Loaded>
      {removing ? <Confirm title={t("knowledge.deleteTitle", { name: removing.name })} body={t("teams.deleteBody")} action={t("common.delete")} onClose={() => setRemoving(null)} onConfirm={() => change(() => api("DELETE", `/orgs/${org.id}/teams/${removing.id}`))} /> : null}
    </SettingsSection>
  );
}
