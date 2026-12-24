"use client";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/providers";
import { api, type Schemas } from "@/lib/api";
import { joinFacts } from "@/lib/locales";
import { useLocalTime } from "@/lib/use-local-time";
import { useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Loaded, SettingsSection, type SettingsProps } from "../shared";

const ACTIONS = ["organization_created", "organization_renamed", "member_role_changed", "member_removed", "invitation_created", "invitation_revoked", "invitation_accepted", "team_created", "team_deleted", "team_member_added", "team_member_removed", "api_key_created", "api_key_revoked",
  "knowledge_base_created", "knowledge_base_changed", "knowledge_base_deleted", "knowledge_base_access_changed", "document_uploaded", "document_version_added", "document_renamed", "document_archived", "document_unarchived", "document_deleted", "document_access_changed", "connector_app_changed", "connector_connected", "connector_removed"] as const;
const ROLES = ["viewer", "editor", "admin", "owner"] as const;
export function Audit({ org }: SettingsProps) {
  const t = useTranslations(), when = useLocalTime(), locale = useLocale(), toast = useToast(), explain = useProblem(), first = useResource<Schemas["AuditPage"]>(`/orgs/${org.id}/audit`);
  const [more, setMore] = useState<Schemas["AuditPage"][]>([]);
  const action = (a: string) => { const key = ACTIONS.find((k) => k === a.replace(".", "_")); return key ? t(`audit.${key}`) : a; };
  const word = (k: string, v: string) => { const role = ROLES.find((r) => r === v); if (role && ["role", "before", "after"].includes(k)) return t(`role.${role}`); return k === "access" ? t(v === "read" ? "keys.readOnly" : "keys.readWrite") : v; };
  return (
    <SettingsSection title={t("settings.audit")}><Loaded from={first}>{(page) => {
      const pages = [page, ...more], next = pages.at(-1)?.next_before;
      return <><ol className="border-t border-line">{pages.flatMap((p) => p.entries).map((e) => (
        <li key={e.id} className="grid gap-x-4 border-b border-line py-3 md:grid-cols-[minmax(0,1fr)_auto]"><p className="min-w-0 wrap-anywhere"><span className="font-medium">{action(e.action)}</span> <bdi className="text-muted">{joinFacts(locale, Object.entries(e.detail).map(([k, v]) => word(k, v)))}</bdi></p>
          <p className="flex flex-wrap gap-x-4 text-13 text-muted"><bdi>{e.actor}</bdi><time dateTime={e.created_at}>{when(e.created_at)}</time></p></li>))}</ol>
        {next ? <Button className="mt-4" onClick={() => void api<Schemas["AuditPage"]>("GET", `/orgs/${org.id}/audit?before=${next}`).then((p) => setMore((m) => [...m, p]), (e: unknown) => toast(explain(e)))}>{t("audit.more")}</Button> : null}</>;
    }}</Loaded></SettingsSection>
  );
}
