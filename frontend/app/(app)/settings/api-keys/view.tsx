"use client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useChecks } from "@/components/auth/checks";
import { Button } from "@/components/ui/button";
import { Select, TextField } from "@/components/ui/field";
import { Form } from "@/components/ui/form";
import { api, type Schemas } from "@/lib/api";
import { useLocalTime } from "@/lib/use-local-time";
import { useResource } from "@/lib/use-resource";
import { Loaded, row, SecretOnce, SettingsSection, useChange, type SettingsProps } from "../shared";
export function Keys({ org }: SettingsProps) {
  const t = useTranslations(), when = useLocalTime(), checks = useChecks(), keys = useResource<Schemas["KeyOut"][]>(`/orgs/${org.id}/api-keys`), change = useChange(keys.reload);
  const [access, setAccess] = useState("read"), [secret, setSecret] = useState<string | null>(null), label = { read: t("keys.readOnly"), write: t("keys.readWrite") };
  return (
    <SettingsSection title={t("settings.keys")}>
      {secret ? <SecretOnce note={t("keys.note")} value={secret} onClose={() => setSecret(null)} /> : null}
      <Form className="mb-6 flex flex-wrap items-end gap-3" submit={t("keys.create")} check={checks("name")} onSubmit={async ({ name }) => { setSecret((await api<Schemas["KeyCreated"]>("POST", `/orgs/${org.id}/api-keys`, { name, access })).key); keys.reload(); }}>
        {(errors) => <><div className="min-w-56 flex-1"><TextField label={t("knowledge.name")} name="name" error={errors.name} maxLength={100} /></div><Select label={t("knowledge.access")} value={access} onChange={setAccess} options={(["read", "write"] as const).map((v) => ({ value: v, label: label[v] }))} /></>}</Form>
      <Loaded from={keys}>{(all) => all.length === 0 ? <p className="text-muted">{t("keys.empty")}</p> : <ul className="border-t border-line">{all.map((k) => <li key={k.id} className={row}>
        <div className="min-w-0 flex-1 basis-48"><p className="font-medium wrap-anywhere"><bdi>{k.name}</bdi></p><p className="text-13 text-muted"><code dir="ltr" className="font-mono">{k.prefix}…</code> <bdi>{k.owner}</bdi></p></div>
        <span>{label[k.access]}</span><span className="text-muted">{k.last_used_at ? when(k.last_used_at, false) : t("keys.never")}</span>
        <Button variant="quiet" onClick={() => change(() => api("DELETE", `/orgs/${org.id}/api-keys/${k.id}`))}>{t("common.delete")}</Button></li>)}</ul>}</Loaded>
    </SettingsSection>
  );
}
