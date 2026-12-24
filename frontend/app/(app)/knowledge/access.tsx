"use client";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Button, IconButton } from "@/components/ui/button";
import { Checkbox, Select } from "@/components/ui/field";
import { Dialog, Menu, MenuItem } from "@/components/ui/overlay";
import { api, type Schemas } from "@/lib/api";
import { useProblem } from "@/lib/use-problem";
import { useResource } from "@/lib/use-resource";
import { Loaded, type SettingsProps } from "../settings/shared";

type Level = Schemas["Grant"]["level"];
type Grant = { principal_id: string; level: Level };
type Props = Pick<SettingsProps, "org"> & { title: string; path: string; levels: readonly Level[]; onClose: () => void; onSaved: () => void };
/** Who may read, edit or manage: for a knowledge base always a list, for one document an optional restriction. */
export function AccessDialog(props: Props & { document?: boolean }) {
  const current = useResource<Grant[] | { restricted: boolean; grants: Grant[] }>(props.path);
  return (
    <Dialog open onOpenChange={(o) => { if (!o) props.onClose(); }} title={props.title}>
      <Loaded from={current}>{(data) => <Editor {...props} start={Array.isArray(data) ? { restricted: true, grants: data } : data} />}</Loaded>
    </Dialog>
  );
}
function Editor({ org, path, levels, document, start, onClose, onSaved }: Props & { document?: boolean; start: { restricted: boolean; grants: Grant[] } }) {
  const t = useTranslations(), explain = useProblem(), members = useResource<Schemas["MemberOut"][]>(`/orgs/${org.id}/members`), teams = useResource<Schemas["TeamOut"][]>(`/orgs/${org.id}/teams`);
  const [grants, setGrants] = useState(start.grants), [restricted, setRestricted] = useState(start.restricted), [failure, setFailure] = useState<string | null>(null), [busy, setBusy] = useState(false);
  const everyone = document ? [] : [{ id: org.id, name: t("knowledge.everyone") }];
  const known = [...everyone, ...(teams.data ?? []).map((x) => ({ id: x.id, name: x.name })), ...(members.data ?? []).map((m) => ({ id: m.user_id, name: m.name }))];
  const nameOf = (id: string) => known.find((k) => k.id === id)?.name ?? "…", free = known.filter((k) => !grants.some((g) => g.principal_id === k.id));
  const save = async () => {
    setBusy(true); setFailure(null);
    try { await api("PUT", path, document ? { restricted, grants: restricted ? grants : [] } : { grants }); onSaved(); onClose(); } catch (e) { setFailure(explain(e)); setBusy(false); }
  };
  return (
    <div className="grid gap-4">
      {document ? <Checkbox label={t("doc.restrict")} checked={restricted} onChange={setRestricted} /> : null}
      {restricted ? <>
        {grants.length ? <ul className="border-t border-line">{grants.map((g) => (
          <li key={g.principal_id} className="flex flex-wrap items-center gap-2 border-b border-line py-2"><bdi className="min-w-24 flex-1 wrap-anywhere">{nameOf(g.principal_id)}</bdi>
            <Select label={`${t("knowledge.access")}: ${nameOf(g.principal_id)}`} value={g.level} options={levels.map((l) => ({ value: l, label: t(`level.${l}`) }))} onChange={(level) => setGrants((all) => all.map((x) => (x.principal_id === g.principal_id ? { ...x, level: level as Level } : x)))} />
            <IconButton label={`${t("members.remove")}: ${nameOf(g.principal_id)}`} onClick={() => setGrants((all) => all.filter((x) => x.principal_id !== g.principal_id))}><X size={14} /></IconButton></li>))}</ul> : null}
        {free.length ? <div><Menu align="start" trigger={<Button>{t("doc.addPerson")}</Button>}>{free.map((k) => <MenuItem key={k.id} onSelect={() => setGrants((all) => [...all, { principal_id: k.id, level: "read" }])}><bdi>{k.name}</bdi></MenuItem>)}</Menu></div> : null}
      </> : null}
      {failure ? <p role="alert" className="border-s-2 border-unsupported ps-3">{failure}</p> : null}
      <div className="flex flex-wrap justify-end gap-2"><Button variant="quiet" onClick={onClose}>{t("common.cancel")}</Button><Button variant="primary" disabled={busy} onClick={() => void save()}>{t("doc.save")}</Button></div>
    </div>
  );
}
